
"""
R.E.P.O. backend.

/analyze         -> read-only repository analysis and recommendations
/license-preview -> retrieve and preview an official license
/approve         -> execute one independently approved proposal
/undo            -> undo a created PR, issue, or metadata change

Every endpoint requires the shared secret REPO_API_TOKEN in the
X-Repo-Token header.
"""

from dotenv import load_dotenv

load_dotenv()

import hmac
import json
import logging
import os
import threading
import uuid

from collections import deque
from datetime import date
from time import monotonic
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import config
import state
import tools
from agent import RepositoryUnreadable, run_agent
from licenses import (
    LICENSE_OPTIONS,
    fetch_license_template,
    prepare_license_content,
)
from proposals import build_proposals, sha

# uvicorn configures this logger, so the lines reach the console of the server.
logger = logging.getLogger("uvicorn.error")

API_TOKEN = os.environ.get("REPO_API_TOKEN", "").strip()

if not API_TOKEN:
    raise RuntimeError(
        "REPO_API_TOKEN is not set. Generate one with "
        "python -c \"import secrets; print(secrets.token_urlsafe(32))\", "
        "put it in backend/.env, and paste the same value on the "
        "extension's options page."
    )


SANDBOX_ORG = config.sandbox_org()

ALLOWED_REPOS = set(config.SANDBOX_REPO_NAMES)

if not SANDBOX_ORG:
    logging.getLogger("uvicorn.error").warning(
        "SANDBOX_ORG is not set: no repository is treated as a sandbox "
        "repository."
    )


app = FastAPI(title="R.E.P.O. backend")

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://.*$",
    allow_methods=["POST"],
    allow_headers=["Content-Type", "X-Repo-Token"],
)


def rate_limit(request: Request):
    """Refuse a request when its endpoint has been called too often."""

    path = request.url.path
    limit, window = RATE_LIMITS[path]
    now = monotonic()

    with HITS_LOCK:
        hits = HITS.setdefault(path, deque())

        while hits and now - hits[0] >= window:
            hits.popleft()

        if len(hits) >= limit:
            wait = int(window - (now - hits[0])) + 1
            raise HTTPException(
                429,
                "Too many requests. Try again in a moment.",
                headers={"Retry-After": str(wait)},
            )

        hits.append(now)


def require_token(x_repo_token: str | None = Header(default=None)):
    """Refuse any request that does not carry the shared secret."""

    supplied = (x_repo_token or "").encode("utf-8")

    if not hmac.compare_digest(supplied, API_TOKEN.encode("utf-8")):
        raise HTTPException(
            401,
            "Missing or invalid access token.",
        )


# A run is only useful while the user is reviewing it, so it expires. An
# expired run must be analyzed again. Actions stay, so that Undo still works
# after a restart.
RUN_TTL_SECONDS = 24 * 60 * 60

RUNS = state.Store("runs", ttl=RUN_TTL_SECONDS)
ACTIONS = state.Store("actions")
IDEMPOTENCY = state.Store("idempotency")

# The stores are bounded: when one is full the oldest entry is dropped.
MAX_RUNS = 200
MAX_ACTIONS = 1000


def remember(store: dict, key: str, value: dict, limit: int) -> None:
    """Store a value, dropping the oldest entries beyond the limit."""

    store[key] = value

    excess = len(store) - limit

    for oldest in list(store)[:max(excess, 0)]:
        del store[oldest]


# Requests allowed per endpoint in a sliding window of seconds. The limits are
# per process, not per caller: this backend serves one person. /analyze is the
# expensive one (up to 15 model calls each).
RATE_LIMITS = {
    "/analyze": (10, 60),
    "/license-preview": (30, 60),
    "/approve": (30, 60),
    "/undo": (30, 60),
}
HITS: dict[str, deque] = {}
HITS_LOCK = threading.Lock()

# Approvals and undos run one at a time. Their endpoints are synchronous, so
# FastAPI runs them in a thread pool; without this lock two identical requests
# could both pass the idempotency check before either one stored its result.
# Fine for a single-user tool; a per-key lock would be the refinement if
# several users ever shared one backend.
WRITE_LOCK = threading.Lock()


# -------------------------------------------------------------
# Helpers
# -------------------------------------------------------------

def is_allowed_repo(repo: str) -> bool:
    parts = repo.lower().split("/")

    return (
        len(parts) == 2
        and bool(SANDBOX_ORG)
        and parts[0] == SANDBOX_ORG
        and parts[1] in ALLOWED_REPOS
    )


def action_response(
    action_id: str,
    result: dict,
    already_done: bool,
) -> dict:
    """Unified response for PR, issue, and metadata operations."""

    return {
        "status": "ok",
        "already_done": already_done,
        "action_id": action_id,
        "kind": result.get("kind"),
        "url": result.get("url"),
        "number": result.get("number"),
        "external": result.get("external", False),
        "owned": result.get("owned", False),
        "fork": result.get("fork"),
        "repo": result.get("repo"),
        "note": result.get("note"),
        "result": result,
    }


# -------------------------------------------------------------
# Request models
# -------------------------------------------------------------

# Field bounds are generous: they only stop absurd payloads from being parsed.
# The endpoints keep their own, tighter rules (and their own error codes).

class AnalyzeIn(BaseModel):
    repo: str = Field(max_length=200)


class LicensePreviewIn(BaseModel):
    run_id: str = Field(max_length=64)
    proposal_id: str = Field(max_length=32)
    license_key: str = Field(max_length=50)
    copyright_holder: str = Field(max_length=1000)
    year: int | None = None


class ApproveIn(BaseModel):
    run_id: str = Field(max_length=64)
    proposal_id: str = Field(max_length=32)
    diff_hash: str = Field(max_length=128)

    # Editable file content for PR proposals.
    file_content: str | None = Field(default=None, max_length=100_000)

    # Editable repository metadata.
    description: str | None = Field(default=None, max_length=1000)
    topics: list[Annotated[str, Field(max_length=100)]] | None = Field(
        default=None, max_length=50
    )

    # Selected license.
    license_key: str | None = Field(default=None, max_length=50)


class UndoIn(BaseModel):
    action_id: str = Field(max_length=64)


# -------------------------------------------------------------
# Security Shield
# -------------------------------------------------------------

def shield_for_extension(shield: dict) -> dict:
    warnings = []

    for finding in shield.get("findings", []):
        message = (
            f"{finding.get('source', 'Repository')}: "
            f"{finding.get('rule', 'Security warning')}"
        )

        excerpt = finding.get("excerpt")

        if excerpt:
            message += f' ("{excerpt.strip()}")'

        warnings.append(message)

    return {
        "flagged": shield.get("flagged", False),
        "warnings": warnings,
    }


# =============================================================
# ANALYZE
# =============================================================

@app.post("/analyze", dependencies=[Depends(require_token), Depends(rate_limit)])
def analyze(body: AnalyzeIn):

    try:
        repo = tools._check_repo_name(
            body.repo.strip()
        )

    except ValueError:
        raise HTTPException(
            400,
            "repo must look like owner/name",
        )

    try:
        result = run_agent(repo)

    except RepositoryUnreadable as e:
        raise HTTPException(
            404,
            str(e),
        )

    except Exception:
        logger.exception("Analysis failed for %s", repo)
        raise HTTPException(
            502,
            "The analysis failed. See the backend log for details.",
        )

    if "error" in result:
        raise HTTPException(
            429,
            result["error"],
        )

    shield = result.get("shield", {})
    shield_flagged = shield.get("flagged", False)

    can_write = not shield_flagged
    sandbox = is_allowed_repo(repo)
    read_only_reason = None

    # Classify repositories using the identity of the contribution token.
    # Sandbox repositories keep their dedicated workflow. If the account
    # cannot be verified (for example no contribution token is configured),
    # the analysis is still returned, read-only: /approve re-checks ownership
    # before any write and would refuse anyway.
    try:
        owned = False if sandbox else tools.is_owned_repo(repo)
    except Exception:
        owned = False
        can_write = False
        read_only_reason = (
            "The GitHub account used for writing could not be verified, "
            "so this analysis is read-only."
        )

    proposals = build_proposals(
        repo,
        result["score"]["checks"],
        result,
    )

    run_id = result["run_id"]

    remember(
        RUNS,
        run_id,
        {
            "repo": repo,
            "proposals": {
                proposal["id"]: proposal
                for proposal in proposals
            },
            "shield_flagged": shield_flagged,
            "owned": owned,
            "license_previews": {},
        },
        MAX_RUNS,
    )

    return {
        "run_id": run_id,
        "repo": repo,
        "external": not sandbox and not owned,
        "owned": owned,
        "can_write": can_write,
        "writes_blocked": shield_flagged,
        "read_only_reason": read_only_reason,
        "summary": result.get("summary"),
        "license": result.get("license"),
        "languages": result.get("languages"),
        "score": result["score"],
        "shield": shield_for_extension(shield),
        "proposals": proposals,
    }


# =============================================================
# LICENSE PREVIEW
# =============================================================

@app.post("/license-preview", dependencies=[Depends(require_token), Depends(rate_limit)])
def license_preview(body: LicensePreviewIn):

    run = RUNS.get(body.run_id)

    if not run:
        raise HTTPException(
            404,
            "Unknown analysis run. Analyze the repository again.",
        )

    if run["shield_flagged"]:
        raise HTTPException(
            403,
            "License previews are blocked because Shield detected warnings.",
        )

    proposal = run["proposals"].get(body.proposal_id)

    if not proposal or proposal.get("kind") != "add_license":
        raise HTTPException(
            404,
            "Unknown license proposal.",
        )

    if body.license_key not in LICENSE_OPTIONS:
        raise HTTPException(
            400,
            "Unsupported license selection.",
        )

    holder = " ".join(body.copyright_holder.split())

    if not holder or len(holder) > 200:
        raise HTTPException(
            400,
            "Enter a valid copyright holder (maximum 200 characters).",
        )

    year = (
        body.year
        if body.year is not None
        else date.today().year
    )

    if year < 1900 or year > date.today().year + 1:
        raise HTTPException(
            400,
            "Invalid copyright year.",
        )

    try:
        template = fetch_license_template(
            body.license_key
        )

        content = prepare_license_content(
            template,
            holder,
            year,
        )

    except ValueError:
        logger.exception(
            "License template download failed (run %s, license %s)",
            body.run_id,
            body.license_key,
        )
        raise HTTPException(
            502,
            "Could not retrieve the official license text. Try again in a moment.",
        )

    if len(content) > 50000:
        raise HTTPException(
            400,
            "License text exceeds the allowed size.",
        )

    content_hash = sha(content)

    run.setdefault(
        "license_previews",
        {},
    )[body.proposal_id] = {
        "license_key": body.license_key,
        "copyright_holder": holder,
        "year": year,
        "content_hash": content_hash,
        "content": content,
        "name": template["name"],
    }

    RUNS[body.run_id] = run

    return {
        "status": "ok",
        "license_key": body.license_key,
        "name": template["name"],
        "description": template["description"],
        "permissions": template["permissions"],
        "conditions": template["conditions"],
        "limitations": template["limitations"],
        "html_url": template["html_url"],
        "file_path": "LICENSE",
        "file_content": content,
        "content_hash": content_hash,
    }


# =============================================================
# APPROVE
# =============================================================

@app.post("/approve", dependencies=[Depends(require_token), Depends(rate_limit)])
def approve(body: ApproveIn):
    with WRITE_LOCK:
        return _approve(body)


def _approve(body: ApproveIn):

    run = RUNS.get(body.run_id)

    if not run:
        raise HTTPException(
            404,
            "Unknown run. Analyze the repository again.",
        )

    repo = run["repo"]
    sandbox = is_allowed_repo(repo)
    owned = bool(run.get("owned", False))

    # Re-check the authenticated account before any write. This prevents
    # a run analyzed under one GitHub identity from being approved under another.
    if not sandbox:
        try:
            currently_owned = tools.is_owned_repo(repo)
        except Exception:
            logger.exception(
                "Could not verify the GitHub account before approving %s (run %s)",
                repo,
                body.run_id,
            )
            raise HTTPException(
                503,
                "Could not verify the GitHub account before approval. "
                "Check the backend configuration.",
            )

        if currently_owned != owned:
            raise HTTPException(
                409,
                "The repository ownership classification changed. "
                "Analyze the repository again before approving.",
            )

    # Never permit writes when Shield detects prompt injection.
    if run["shield_flagged"]:
        raise HTTPException(
            403,
            "Writes are blocked because the repository contains "
            "prompt-injection warnings.",
        )

    proposal = run["proposals"].get(
        body.proposal_id
    )

    if not proposal:
        raise HTTPException(
            404,
            "Unknown proposal.",
        )

    # Verify the original proposal has not changed.
    # Compare bytes: compare_digest raises on a str that is not ASCII.
    if not hmac.compare_digest(
        body.diff_hash.encode("utf-8"),
        proposal["diff_hash"].encode("utf-8"),
    ):
        raise HTTPException(
            409,
            "The approved proposal has changed. Nothing was written.",
        )

    kind = proposal["kind"]

    approved_content = (
        body.file_content
        if body.file_content is not None
        else proposal.get("file_content")
    )

    approved_description = (
        body.description
        if body.description is not None
        else proposal.get("suggested_description")
    )

    approved_topics = (
        body.topics
        if body.topics is not None
        else proposal.get("suggested_topics")
    )

    # ---------------------------------------------------------
    # Validate license
    # ---------------------------------------------------------

    if kind == "add_license":

        if body.license_key not in LICENSE_OPTIONS:
            raise HTTPException(
                400,
                "Choose a supported license first.",
            )

        preview = run.get(
            "license_previews",
            {},
        ).get(body.proposal_id)

        if not preview:
            raise HTTPException(
                400,
                "Preview the selected license before approving it.",
            )

        if preview["license_key"] != body.license_key:
            raise HTTPException(
                409,
                "The selected license does not match the preview.",
            )

        if not isinstance(body.file_content, str):
            raise HTTPException(
                400,
                "The approved license text is missing.",
            )

        if not hmac.compare_digest(
            sha(body.file_content),
            preview["content_hash"],
        ):
            raise HTTPException(
                409,
                "The license text differs from the reviewed preview. "
                "Preview it again.",
            )

        approved_content = body.file_content

        try:
            tools._validate_pr(
                proposal["title"],
                "LICENSE",
                approved_content,
            )

        except ValueError as exc:
            raise HTTPException(
                400,
                str(exc),
            )

    elif kind == "recommendation":

        raise HTTPException(
            400,
            "This recommendation does not have an executable action yet.",
        )

    # ---------------------------------------------------------
    # Validate ordinary file proposals
    # ---------------------------------------------------------

    elif kind == "open_pr":

        try:
            tools._validate_pr(
                proposal["title"],
                proposal["file_path"],
                approved_content,
            )

        except ValueError as exc:
            raise HTTPException(
                400,
                str(exc),
            )

    # ---------------------------------------------------------
    # Validate description
    # ---------------------------------------------------------

    elif kind == "update_description":

        if not isinstance(approved_description, str):
            raise HTTPException(
                400,
                "A repository description is required.",
            )

        approved_description = approved_description.strip()

        if not approved_description:
            raise HTTPException(
                400,
                "The repository description cannot be empty.",
            )

        if len(approved_description) > 350:
            raise HTTPException(
                400,
                "The repository description cannot exceed 350 characters.",
            )

    # ---------------------------------------------------------
    # Validate topics
    # ---------------------------------------------------------

    elif kind == "update_topics":

        if not isinstance(approved_topics, list):
            raise HTTPException(
                400,
                "A list of repository topics is required.",
            )

        if len(approved_topics) > 20:
            raise HTTPException(
                400,
                "A maximum of 20 topics is allowed.",
            )

        if not all(
            isinstance(topic, str)
            for topic in approved_topics
        ):
            raise HTTPException(
                400,
                "Every topic must be a string.",
            )

    # ---------------------------------------------------------
    # Validate issue
    # ---------------------------------------------------------

    elif kind == "create_issue":

        if not sandbox:
            raise HTTPException(
                403,
                "Issues can only be created in approved sandbox repositories.",
            )

    else:

        raise HTTPException(
            400,
            "Unsupported proposal type.",
        )

    if not sandbox and kind == "create_issue":
        raise HTTPException(
            403,
            "External issue creation is not enabled.",
        )

    # ---------------------------------------------------------
    # Idempotency
    # ---------------------------------------------------------

    payload_for_hash = {
        "file_content": (
            approved_content
            if kind in {"open_pr", "add_license"}
            else None
        ),
        "license_key": (
            body.license_key
            if kind == "add_license"
            else None
        ),
        "description": (
            approved_description
            if kind == "update_description"
            else None
        ),
        "topics": (
            approved_topics
            if kind == "update_topics"
            else None
        ),
    }

    content_hash = sha(
        json.dumps(
            payload_for_hash,
            sort_keys=True,
            ensure_ascii=False,
        )
    )

    key = sha(
        f"{repo}|{body.proposal_id}|"
        f"{proposal['diff_hash']}|{content_hash}"
    )

    existing_id = IDEMPOTENCY.get(key)

    if existing_id:
        existing = ACTIONS.get(existing_id)

        if existing and not existing["undone"]:
            return action_response(
                existing_id,
                existing,
                True,
            )

    # ---------------------------------------------------------
    # Execute approved action
    # ---------------------------------------------------------

    try:

        if kind in {"open_pr", "add_license"}:

            file_path = (
                "LICENSE"
                if kind == "add_license"
                else proposal["file_path"]
            )

            if sandbox:

                result = tools.open_pr(
                    repo_name=repo,
                    title=proposal["title"],
                    body=proposal["body"],
                    file_path=file_path,
                    file_content=approved_content,
                )

            elif owned:

                result = tools.open_owned_pr(
                    repo_name=repo,
                    title=proposal["title"],
                    body=proposal["body"],
                    file_path=file_path,
                    file_content=approved_content,
                )

            else:

                result = tools.open_external_pr(
                    repo_name=repo,
                    title=proposal["title"],
                    body=proposal["body"],
                    file_path=file_path,
                    file_content=approved_content,
                )

        elif kind == "update_description":

            result = tools.update_description(
                repo_name=repo,
                description=approved_description,
                external=not sandbox and not owned,
                owned=owned,
            )

        elif kind == "update_topics":

            result = tools.update_topics(
                repo_name=repo,
                topics=approved_topics,
                external=not sandbox and not owned,
                owned=owned,
            )

        elif kind == "create_issue":

            result = tools.create_issue(
                repo_name=repo,
                title=proposal["title"],
                body=proposal["body"],
            )

        else:

            raise HTTPException(
                400,
                "Unsupported proposal type.",
            )

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            400,
            str(exc),
        )

    except Exception:
        logger.exception(
            "GitHub operation failed for %s (run %s, proposal %s)",
            repo,
            body.run_id,
            body.proposal_id,
        )
        raise HTTPException(
            502,
            "The GitHub operation failed and nothing was recorded. "
            "See the backend log for details.",
        )

    # ---------------------------------------------------------
    # Store action for Undo
    # ---------------------------------------------------------

    action_id = uuid.uuid4().hex

    action = {
        **result,
        "repo": repo,
        "proposal_id": body.proposal_id,
        "proposal_kind": kind,
        "owned": owned,
        "license_key": (
            body.license_key
            if kind == "add_license"
            else None
        ),
        "undone": False,
    }

    remember(ACTIONS, action_id, action, MAX_ACTIONS)
    remember(IDEMPOTENCY, key, action_id, MAX_ACTIONS)

    logger.info(
        "Approved %s on %s (run %s, proposal %s, action %s): %s",
        kind,
        repo,
        body.run_id,
        body.proposal_id,
        action_id,
        action.get("url") or "no URL",
    )

    return action_response(
        action_id,
        action,
        False,
    )


# =============================================================
# UNDO
# =============================================================

@app.post("/undo", dependencies=[Depends(require_token), Depends(rate_limit)])
def undo(body: UndoIn):
    with WRITE_LOCK:
        return _undo(body)


def _undo(body: UndoIn):

    action = ACTIONS.get(body.action_id)

    if not action:
        raise HTTPException(
            404,
            "Unknown action.",
        )

    if action["undone"]:
        return {
            "status": "ok",
            "note": "This action has already been undone.",
        }

    repo = action["repo"]
    kind = action.get("kind")
    proposal_kind = action.get("proposal_kind")

    try:

        # -----------------------------------------------------
        # Undo repository metadata
        # -----------------------------------------------------

        if proposal_kind in {
            "update_description",
            "update_topics",
        }:

            if (
                not is_allowed_repo(repo)
                and not action.get("external")
                and not action.get("owned")
            ):
                raise HTTPException(
                    403,
                    "This repository is not allowlisted or owned by the authenticated account.",
                )

            previous_description = None
            previous_topics = None

            if proposal_kind == "update_description":

                previous_description = action.get("previous")

                if previous_description is None:
                    previous_description = ""

            elif proposal_kind == "update_topics":

                previous_topics = action.get("previous", [])

            result = tools.restore_metadata(
                repo_name=repo,
                external=action.get("external", False),
                description=previous_description,
                topics=previous_topics,
                owned=action.get("owned", False),
            )

        # -----------------------------------------------------
        # Undo external PR
        # -----------------------------------------------------

        elif action.get("external"):

            result = tools.undo_external_action(
                repo_name=repo,
                number=action["number"],
                branch=action["branch"],
                head_repo=action["head_repo"],
            )

        elif action.get("owned"):

            result = tools.undo_owned_action(
                repo_name=repo,
                number=action["number"],
                branch=action["branch"],
                head_repo=action["head_repo"],
            )

        # -----------------------------------------------------
        # Undo sandbox PR or issue
        # -----------------------------------------------------

        else:

            if not is_allowed_repo(repo):
                raise HTTPException(
                    403,
                    "This repository is not allowlisted.",
                )

            result = tools.undo_action(
                repo_name=repo,
                kind=kind,
                number=action["number"],
                branch=action.get("branch"),
            )

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "GitHub undo failed for %s (action %s)",
            repo,
            body.action_id,
        )
        raise HTTPException(
            502,
            "The undo failed and the action is still open. "
            "See the backend log for details.",
        )

    action["undone"] = True
    ACTIONS[body.action_id] = action

    logger.info(
        "Undid %s on %s (action %s)",
        proposal_kind,
        repo,
        body.action_id,
    )

    return {
        "status": "ok",
        "note": result.get(
            "note",
            "The action was successfully undone.",
        ),
    }
