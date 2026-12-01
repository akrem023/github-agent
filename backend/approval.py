"""
What /approve does for each kind of proposal.

server.py runs the checks that are the same for every proposal (the run
exists, the account still owns the repository, Shield is quiet, the diff
hash matches). What is left is specific to one kind of proposal, and it
lives here as one validator and one executor per kind:

    validate(...)  -> raises HTTPException when the approval is not acceptable
    execute(...)   -> performs the one GitHub operation and returns its result

Nothing in this module reads or writes the stores; server.py does that.
"""

import hmac
import json

from dataclasses import dataclass

from fastapi import HTTPException

import tools
from licenses import LICENSE_OPTIONS
from proposals import sha


@dataclass
class Approved:
    """The values the user approved, after validation.

    Each field is the value from the request when it was sent, otherwise the
    value from the stored proposal. Validators may tidy a value (the
    description is stripped) or replace it (a license uses the reviewed text).
    """

    content: str | None = None
    description: str | None = None
    topics: list | None = None


def approved_values(body, proposal: dict) -> Approved:
    """Pick what is approved: the request's value, else the proposal's."""

    return Approved(
        content=(
            body.file_content
            if body.file_content is not None
            else proposal.get("file_content")
        ),
        description=(
            body.description
            if body.description is not None
            else proposal.get("suggested_description")
        ),
        topics=(
            body.topics
            if body.topics is not None
            else proposal.get("suggested_topics")
        ),
    )


# -------------------------------------------------------------
# Validators: one per kind of proposal
# -------------------------------------------------------------

def _validate_pr_content(title: str, file_path: str, content) -> None:
    try:
        tools._validate_pr(title, file_path, content)

    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _validate_license(body, run, proposal, approved, sandbox) -> None:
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

    approved.content = body.file_content

    _validate_pr_content(
        proposal["title"],
        "LICENSE",
        approved.content,
    )


def _validate_recommendation(body, run, proposal, approved, sandbox) -> None:
    raise HTTPException(
        400,
        "This recommendation does not have an executable action yet.",
    )


def _validate_file_proposal(body, run, proposal, approved, sandbox) -> None:
    _validate_pr_content(
        proposal["title"],
        proposal["file_path"],
        approved.content,
    )


def _validate_description(body, run, proposal, approved, sandbox) -> None:
    if not isinstance(approved.description, str):
        raise HTTPException(
            400,
            "A repository description is required.",
        )

    approved.description = approved.description.strip()

    if not approved.description:
        raise HTTPException(
            400,
            "The repository description cannot be empty.",
        )

    if len(approved.description) > 350:
        raise HTTPException(
            400,
            "The repository description cannot exceed 350 characters.",
        )


def _validate_topics(body, run, proposal, approved, sandbox) -> None:
    if not isinstance(approved.topics, list):
        raise HTTPException(
            400,
            "A list of repository topics is required.",
        )

    if len(approved.topics) > 20:
        raise HTTPException(
            400,
            "A maximum of 20 topics is allowed.",
        )

    if not all(
        isinstance(topic, str)
        for topic in approved.topics
    ):
        raise HTTPException(
            400,
            "Every topic must be a string.",
        )


def _validate_issue(body, run, proposal, approved, sandbox) -> None:
    if not sandbox:
        raise HTTPException(
            403,
            "Issues can only be created in approved sandbox repositories.",
        )


VALIDATORS = {
    "add_license": _validate_license,
    "recommendation": _validate_recommendation,
    "open_pr": _validate_file_proposal,
    "update_description": _validate_description,
    "update_topics": _validate_topics,
    "create_issue": _validate_issue,
}


def validate(kind, body, run, proposal, approved, sandbox) -> None:
    """Check the approval for this kind of proposal, or raise."""

    validator = VALIDATORS.get(kind)

    if validator is None:
        raise HTTPException(
            400,
            "Unsupported proposal type.",
        )

    validator(body, run, proposal, approved, sandbox)


# -------------------------------------------------------------
# Idempotency
# -------------------------------------------------------------

def idempotency_key(
    repo: str,
    proposal_id: str,
    proposal: dict,
    approved: Approved,
    license_key,
) -> str:
    """The same approval of the same content always gives the same key."""

    kind = proposal["kind"]

    payload = {
        "file_content": (
            approved.content
            if kind in {"open_pr", "add_license"}
            else None
        ),
        "license_key": (
            license_key
            if kind == "add_license"
            else None
        ),
        "description": (
            approved.description
            if kind == "update_description"
            else None
        ),
        "topics": (
            approved.topics
            if kind == "update_topics"
            else None
        ),
    }

    content_hash = sha(
        json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
        )
    )

    return sha(
        f"{repo}|{proposal_id}|"
        f"{proposal['diff_hash']}|{content_hash}"
    )


# -------------------------------------------------------------
# Executors: one per kind of proposal
# -------------------------------------------------------------

def _execute_file_proposal(repo, proposal, approved, sandbox, owned) -> dict:
    file_path = (
        "LICENSE"
        if proposal["kind"] == "add_license"
        else proposal["file_path"]
    )

    if sandbox:
        write = tools.open_pr

    elif owned:
        write = tools.open_owned_pr

    else:
        write = tools.open_external_pr

    return write(
        repo_name=repo,
        title=proposal["title"],
        body=proposal["body"],
        file_path=file_path,
        file_content=approved.content,
    )


def _execute_description(repo, proposal, approved, sandbox, owned) -> dict:
    return tools.update_description(
        repo_name=repo,
        description=approved.description,
        external=not sandbox and not owned,
        owned=owned,
    )


def _execute_topics(repo, proposal, approved, sandbox, owned) -> dict:
    return tools.update_topics(
        repo_name=repo,
        topics=approved.topics,
        external=not sandbox and not owned,
        owned=owned,
    )


def _execute_issue(repo, proposal, approved, sandbox, owned) -> dict:
    return tools.create_issue(
        repo_name=repo,
        title=proposal["title"],
        body=proposal["body"],
    )


EXECUTORS = {
    "open_pr": _execute_file_proposal,
    "add_license": _execute_file_proposal,
    "update_description": _execute_description,
    "update_topics": _execute_topics,
    "create_issue": _execute_issue,
}


def execute(repo, proposal, approved, sandbox, owned) -> dict:
    """Perform the approved GitHub operation and return its result."""

    return EXECUTORS[proposal["kind"]](
        repo,
        proposal,
        approved,
        sandbox,
        owned,
    )
