
import base64
import os
import re
import time
import uuid

from github import Auth, Github, GithubException

import config


MAX_README_CHARS = 6000
MAX_READ_BYTES = 5_000_000  # larger files are reported as unreadable
MAX_DEPS_CHARS = 3000
MAX_PR_FILE_CHARS = 50000
MAX_ISSUE_BODY_CHARS = 65000

DEP_FILES = [
    "requirements.txt",
    "pyproject.toml",
    "Pipfile",
    "package.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
]

# Only explicitly approved repository files can be modified.
ALLOWED_PR_PATHS = {
    "LICENSE",
    "README.md",
    "CONTRIBUTING.md",
}

_gh = None
_sandbox_gh = None
_contribution_gh = None


# --------------------------------------------------
# GitHub clients
# --------------------------------------------------

def gh() -> Github:
    """Read-only client for analyzing public repositories."""
    global _gh

    if _gh is None:
        token = os.environ.get("GITHUB_TOKEN")

        if not token:
            raise RuntimeError("GITHUB_TOKEN is not configured.")

        _gh = Github(auth=Auth.Token(token))

    return _gh


def sandbox_gh() -> Github:
    """Write client for approved sandbox repositories."""
    global _sandbox_gh

    if _sandbox_gh is None:
        token = config.sandbox_token()

        if not token:
            raise RuntimeError(
                "GITHUB_SANDBOX_TOKEN is not configured."
            )

        _sandbox_gh = Github(auth=Auth.Token(token))

    return _sandbox_gh


def contribution_gh() -> Github:
    """Client for creating forks and external pull requests."""
    global _contribution_gh

    if _contribution_gh is None:
        token = os.environ.get("GITHUB_CONTRIBUTION_TOKEN")

        if not token:
            raise RuntimeError(
                "GITHUB_CONTRIBUTION_TOKEN is not configured."
            )

        _contribution_gh = Github(auth=Auth.Token(token))

    return _contribution_gh


def authenticated_login() -> str:
    """Return the login associated with the contribution/write token."""
    login = contribution_gh().get_user().login
    if not isinstance(login, str) or not login.strip():
        raise RuntimeError("Could not identify the authenticated GitHub account.")
    return login


def is_owned_repo(repo_name: str) -> bool:
    """Whether repo_name belongs to the authenticated contribution account."""
    repo_name = _check_repo_name(repo_name)
    owner = repo_name.split("/", 1)[0]
    return owner.casefold() == authenticated_login().casefold()


def _get_owned_repo(repo_name: str):
    """Load a repository only if it belongs to the authenticated account."""
    repo_name = _check_repo_name(repo_name)
    client = contribution_gh()
    login = client.get_user().login
    repo = client.get_repo(repo_name)

    if repo.owner.login.casefold() != login.casefold():
        raise ValueError(
            f"{repo_name} is not owned by the authenticated GitHub account."
        )

    return repo


# --------------------------------------------------
# Validation and helpers
# --------------------------------------------------

def _check_repo_name(repo: str) -> str:
    if not isinstance(repo, str):
        raise ValueError("Repository name must be a string.")

    repo = repo.strip()

    if not re.fullmatch(
        r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
        repo,
    ):
        raise ValueError("repo must look like owner/name")

    # "." and ".." match the pattern above but are path segments, not names.
    if any(part in {".", ".."} for part in repo.split("/")):
        raise ValueError("repo must look like owner/name")

    return repo


def _validate_pr(
    title: str,
    file_path: str,
    file_content: str,
):
    """Validate an approved file change before creating a branch."""

    if not isinstance(file_path, str):
        raise ValueError("Invalid file path.")

    if file_path not in ALLOWED_PR_PATHS:
        raise ValueError("This file path is not allowed.")

    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title) > 256
    ):
        raise ValueError("Invalid pull request title.")

    if (
        not isinstance(file_content, str)
        or not file_content.strip()
    ):
        raise ValueError("File content cannot be empty.")

    if len(file_content) > MAX_PR_FILE_CHARS:
        raise ValueError("File content is too large.")


def _decode(content_file, repo=None) -> str:
    """Return the text of a file from the GitHub contents API.

    For files above 1 MB the API sends no inline content: the encoding is
    "none" and the content is empty. Those files are fetched as a git blob
    through `repo` instead, so they are not mistaken for empty files.
    """

    if getattr(content_file, "encoding", "base64") == "base64":
        data = content_file.content

    else:
        if repo is None or not getattr(content_file, "sha", None):
            raise ValueError("The file has no inline content and cannot be fetched.")

        if (getattr(content_file, "size", 0) or 0) > MAX_READ_BYTES:
            raise ValueError("The file is too large to read.")

        blob = repo.get_git_blob(content_file.sha)

        if blob.encoding != "base64":
            raise ValueError("The file could not be read.")

        data = blob.content

    # utf-8-sig drops a leading byte order mark (common in files edited on
    # Windows) and behaves like utf-8 otherwise.
    return base64.b64decode(data).decode(
        "utf-8-sig",
        errors="replace",
    )


def _write_file(
    repo,
    branch,
    title,
    file_path,
    file_content,
):
    """Create or update one approved file on a branch."""

    try:
        existing_file = repo.get_contents(
            file_path,
            ref=branch,
        )

        repo.update_file(
            path=file_path,
            message=f"R.E.P.O.: {title}",
            content=file_content,
            sha=existing_file.sha,
            branch=branch,
        )

    except GithubException as e:
        if e.status != 404:
            raise

        repo.create_file(
            path=file_path,
            message=f"R.E.P.O.: {title}",
            content=file_content,
            branch=branch,
        )


def _delete_branch(repo, branch):
    """Delete a branch if it exists."""

    try:
        repo.get_git_ref(f"heads/{branch}").delete()

    except GithubException as e:
        if e.status != 404:
            raise


# --------------------------------------------------
# Repository analysis
# --------------------------------------------------

def get_repo_info(repo: str) -> dict:
    """Read repository metadata, languages and license."""

    r = gh().get_repo(_check_repo_name(repo))

    return {
        "full_name": r.full_name,
        "description": r.description,
        "topics": r.get_topics(),
        "license": r.license.name if r.license else None,
        "license_spdx": r.license.spdx_id if r.license else None,
        "languages": {
            k: v
            for k, v in r.get_languages().items()
            if isinstance(v, int)
        },
        "stars": r.stargazers_count,
        "default_branch": r.default_branch,
        "pushed_at": (
            r.pushed_at.isoformat()
            if r.pushed_at
            else None
        ),
        "archived": r.archived,
    }


def read_readme(repo: str) -> dict:
    """Read the README, truncated."""

    r = gh().get_repo(_check_repo_name(repo))

    try:
        readme_file = r.get_readme()
        text = _decode(readme_file, r)

    except GithubException as e:
        if e.status == 404:
            return {
                "found": False,
                "path": None,
                "text": "",
                "word_count": 0,
                "truncated": False,
            }

        raise

    return {
        "found": True,
        "path": readme_file.path,
        "text": text[:MAX_README_CHARS],
        "word_count": len(text.split()),
        "truncated": len(text) > MAX_README_CHARS,
    }


def read_dependencies(repo: str) -> dict:
    """Find dependency files at the root and return the first two."""

    r = gh().get_repo(_check_repo_name(repo))

    try:
        root = r.get_contents("")

    except GithubException as e:
        if e.status == 404:
            return {"files": []}

        raise

    names = {f.name: f for f in root}
    found = [n for n in DEP_FILES if n in names][:2]

    files = []

    for name in found:
        content = _decode(r.get_contents(name), r)

        files.append({
            "name": name,
            "text": content[:MAX_DEPS_CHARS],
            "truncated": len(content) > MAX_DEPS_CHARS,
        })

    return {"files": files}


# --------------------------------------------------
# Sandbox PR workflow
# --------------------------------------------------

def open_pr(
    repo_name: str,
    title: str,
    body: str,
    file_path: str,
    file_content: str,
) -> dict:
    """
    Create a PR directly in an approved sandbox repository.
    This function must only be used for sandbox repositories.
    """

    repo_name = _check_repo_name(repo_name)

    _validate_pr(
        title,
        file_path,
        file_content,
    )

    r = sandbox_gh().get_repo(repo_name)
    base_branch = r.default_branch

    branch = f"repo-agent/{uuid.uuid4().hex[:10]}"

    base_ref = r.get_git_ref(f"heads/{base_branch}")

    r.create_git_ref(
        ref=f"refs/heads/{branch}",
        sha=base_ref.object.sha,
    )

    try:
        _write_file(
            r,
            branch,
            title,
            file_path,
            file_content,
        )

        pull = r.create_pull(
            title=title,
            body=body,
            head=branch,
            base=base_branch,
        )

        return {
            "kind": "open_pr",
            "number": pull.number,
            "url": pull.html_url,
            "branch": branch,
            "repo": repo_name,
            "head_repo": repo_name,
            "external": False,
        }

    except Exception:
        _delete_branch(r, branch)
        raise


# --------------------------------------------------
# Authenticated user's own repository workflow
# --------------------------------------------------

def open_owned_pr(
    repo_name: str,
    title: str,
    body: str,
    file_path: str,
    file_content: str,
) -> dict:
    """
    Create a branch and pull request inside the authenticated user's
    own repository. No fork is created for an owned repository.
    """
    repo_name = _check_repo_name(repo_name)
    _validate_pr(title, file_path, file_content)

    repo = _get_owned_repo(repo_name)
    base_branch = repo.default_branch
    branch = f"repo-agent/{uuid.uuid4().hex[:10]}"

    base_ref = repo.get_git_ref(f"heads/{base_branch}")
    repo.create_git_ref(
        ref=f"refs/heads/{branch}",
        sha=base_ref.object.sha,
    )

    try:
        _write_file(
            repo,
            branch,
            title,
            file_path,
            file_content,
        )

        pull = repo.create_pull(
            title=title,
            body=body,
            head=branch,
            base=base_branch,
        )

        return {
            "kind": "open_pr",
            "number": pull.number,
            "url": pull.html_url,
            "branch": branch,
            "repo": repo_name,
            "head_repo": repo.full_name,
            "external": False,
            "owned": True,
        }

    except Exception:
        _delete_branch(repo, branch)
        raise


# --------------------------------------------------
# External fork workflow
# --------------------------------------------------

def get_or_create_fork(upstream_name: str):
    """
    Return the authenticated user's fork of an upstream repository.
    Reuse an existing fork when possible.
    """

    upstream_name = _check_repo_name(upstream_name)

    client = contribution_gh()
    user = client.get_user()
    login = user.login

    upstream = client.get_repo(upstream_name)

    if upstream.owner.login.casefold() == login.casefold():
        raise ValueError(
            f"{upstream_name} belongs to your authenticated account. "
            "Use the owned-repository workflow instead of creating a fork."
        )

    fork_name = f"{login}/{upstream.name}"
    created = False

    try:
        fork = client.get_repo(fork_name)

        parent = fork.parent

        if (
            not parent
            or parent.full_name.lower()
            != upstream.full_name.lower()
        ):
            raise ValueError(
                f"{fork_name} exists but is not a fork "
                f"of {upstream_name}."
            )

    except GithubException as e:
        if e.status != 404:
            raise

        fork = upstream.create_fork()
        created = True

        # GitHub creates forks asynchronously.
        for _ in range(15):
            try:
                fork = client.get_repo(fork_name)
                break

            except GithubException as poll_error:
                if poll_error.status != 404:
                    raise

                time.sleep(1)

        else:
            raise RuntimeError(
                "Fork creation was accepted, but the fork is not "
                "available yet. Please retry shortly."
            )

    return fork, created


def open_external_pr(
    repo_name: str,
    title: str,
    body: str,
    file_path: str,
    file_content: str,
) -> dict:
    """
    Create or reuse a fork, commit the approved file change there,
    and open a pull request against the original repository.

    Never writes files or branches directly to the upstream repository.
    """

    repo_name = _check_repo_name(repo_name)

    _validate_pr(
        title,
        file_path,
        file_content,
    )

    client = contribution_gh()

    upstream = client.get_repo(repo_name)

    if upstream.owner.login.casefold() == client.get_user().login.casefold():
        raise ValueError(
            f"{repo_name} is owned by your account. "
            "Use open_owned_pr() instead of the external fork workflow."
        )

    fork, fork_created = get_or_create_fork(repo_name)

    base_branch = upstream.default_branch

    branch = f"repo-agent/{uuid.uuid4().hex[:10]}"

    # Create the working branch inside the user's fork, starting from the
    # current tip of the upstream default branch. A fork that was never synced
    # lags behind upstream, and a branch cut from its own tip would put the
    # pull request on an outdated base. Commits of the upstream repository are
    # visible from its forks, so the branch can start from one.
    upstream_tip = upstream.get_git_ref(f"heads/{base_branch}").object.sha

    fork.create_git_ref(
        ref=f"refs/heads/{branch}",
        sha=upstream_tip,
    )

    try:
        # Commit the approved file change to the fork only.
        _write_file(
            fork,
            branch,
            title,
            file_path,
            file_content,
        )

        # The upstream repository is only used to open the PR.
        pull = upstream.create_pull(
            title=title,
            body=body,
            head=f"{fork.owner.login}:{branch}",
            base=base_branch,
        )

        return {
            "kind": "open_pr",
            "number": pull.number,
            "url": pull.html_url,
            "branch": branch,
            "repo": repo_name,
            "head_repo": fork.full_name,
            "external": True,
            "fork": fork.full_name,
            "fork_created": fork_created,
        }

    except Exception:
        # Clean up only the branch in the user's fork.
        _delete_branch(fork, branch)
        raise


# --------------------------------------------------
# Sandbox issues
# --------------------------------------------------

def create_issue(
    repo_name: str,
    title: str,
    body: str,
) -> dict:
    """Create an issue in an approved sandbox repository only."""

    repo_name = _check_repo_name(repo_name)

    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title) > 256
    ):
        raise ValueError("Invalid issue title.")

    if not isinstance(body, str) or len(body) > MAX_ISSUE_BODY_CHARS:
        raise ValueError("Issue body is too large or invalid.")

    r = sandbox_gh().get_repo(repo_name)

    issue = r.create_issue(
        title=title,
        body=body,
    )

    return {
        "kind": "create_issue",
        "number": issue.number,
        "url": issue.html_url,
        "repo": repo_name,
        "external": False,
    }


# --------------------------------------------------
# Undo sandbox actions
# --------------------------------------------------

def undo_action(
    repo_name: str,
    kind: str,
    number: int,
    branch: str | None = None,
) -> dict:
    """Undo an R.E.P.O. action in a sandbox repository."""

    repo_name = _check_repo_name(repo_name)

    r = sandbox_gh().get_repo(repo_name)

    if kind == "open_pr":
        if not branch or not branch.startswith("repo-agent/"):
            raise ValueError("Invalid R.E.P.O. branch.")

        pull = r.get_pull(number)

        if (
            not pull.head.repo
            or pull.head.repo.full_name.lower() != repo_name.lower()
            or pull.head.ref != branch
        ):
            raise ValueError(
                "Pull request does not match the recorded action."
            )

        pull.edit(state="closed")

        _delete_branch(r, branch)

        return {
            "status": "ok",
            "note": "Sandbox pull request closed and branch deleted.",
        }

    if kind == "create_issue":
        issue = r.get_issue(number)

        if issue.pull_request:
            raise ValueError(
                "The recorded issue is actually a pull request."
            )

        issue.edit(state="closed")

        return {
            "status": "ok",
            "note": "Sandbox issue closed.",
        }

    raise ValueError("Unsupported action type.")


# --------------------------------------------------
# Undo owned-repository PR actions
# --------------------------------------------------

def undo_owned_action(
    repo_name: str,
    number: int,
    branch: str,
    head_repo: str,
) -> dict:
    """Close an R.E.P.O. pull request and delete its branch in the user's repo."""
    repo_name = _check_repo_name(repo_name)
    head_repo = _check_repo_name(head_repo)

    if not branch or not branch.startswith("repo-agent/"):
        raise ValueError("Invalid R.E.P.O. branch.")

    repo = _get_owned_repo(repo_name)

    if head_repo.casefold() != repo.full_name.casefold():
        raise ValueError("The recorded PR head repository does not match the owned repository.")

    pull = repo.get_pull(number)

    if (
        not pull.head.repo
        or pull.head.repo.full_name.casefold() != repo.full_name.casefold()
        or pull.head.ref != branch
    ):
        raise ValueError("Pull request does not match the recorded owned-repository action.")

    pull.edit(state="closed")
    _delete_branch(repo, branch)

    return {
        "status": "ok",
        "note": "Owned-repository pull request closed and branch deleted.",
    }


# --------------------------------------------------
# Undo external PR actions
# --------------------------------------------------

def undo_external_action(
    repo_name: str,
    number: int,
    branch: str,
    head_repo: str,
) -> dict:
    """
    Close an external PR on the upstream repository
    and delete its branch from the user's fork.
    """

    repo_name = _check_repo_name(repo_name)
    head_repo = _check_repo_name(head_repo)

    if not branch or not branch.startswith("repo-agent/"):
        raise ValueError("Invalid R.E.P.O. branch.")

    client = contribution_gh()
    login = client.get_user().login

    if head_repo.split("/")[0].lower() != login.lower():
        raise ValueError(
            "The PR branch is not in the authenticated user's account."
        )

    upstream = client.get_repo(repo_name)
    fork = client.get_repo(head_repo)

    parent = fork.parent

    if (
        not parent
        or parent.full_name.lower() != repo_name.lower()
    ):
        raise ValueError(
            "The recorded fork does not belong to this upstream repository."
        )

    pull = upstream.get_pull(number)

    if (
        not pull.head.repo
        or pull.head.repo.full_name.lower() != head_repo.lower()
        or pull.head.ref != branch
    ):
        raise ValueError(
            "Pull request does not match the recorded external action."
        )

    pull.edit(state="closed")

    _delete_branch(fork, branch)

    return {
        "status": "ok",
        "note": "External pull request closed and fork branch deleted.",
    }

# --------------------------------------------------
# Repository metadata updates
# --------------------------------------------------

def update_description(
    repo_name: str,
    description: str,
    external: bool = False,
    owned: bool = False,
) -> dict:
    """
    Update repository description.

    Sandbox: updates the sandbox repository.
    External: updates the authenticated user's fork only.
    Never updates an external upstream repository.
    """

    repo_name = _check_repo_name(repo_name)

    if not isinstance(description, str):
        raise ValueError("Description must be a string.")

    description = description.strip()

    if len(description) > 350:
        raise ValueError("Description cannot exceed 350 characters.")

    if external and owned:
        raise ValueError("A repository cannot be both external and owned.")

    if external:
        fork, _ = get_or_create_fork(repo_name)
        repo = fork
    elif owned:
        repo = _get_owned_repo(repo_name)
    else:
        repo = sandbox_gh().get_repo(repo_name)

    previous = repo.description or ""

    repo.edit(description=description or None)

    return {
        "kind": "update_description",
        "repo": repo.full_name,
        "external": external,
        "owned": owned,
        "previous": previous,
        "updated": description,
        "note": (
            "Only your fork's description was updated."
            if external
            else (
                "Your own repository's description was updated."
                if owned
                else "Sandbox repository description updated."
            )
        ),
    }


def update_topics(
    repo_name: str,
    topics: list,
    external: bool = False,
    owned: bool = False,
) -> dict:
    """
    Update repository topics.

    Sandbox: updates the sandbox repository.
    External: updates the authenticated user's fork only.
    Never updates an external upstream repository.
    """

    repo_name = _check_repo_name(repo_name)

    if not isinstance(topics, list):
        raise ValueError("Topics must be a list.")

    if len(topics) > 20:
        raise ValueError("A maximum of 20 topics is allowed.")

    clean_topics = []

    for topic in topics:
        if not isinstance(topic, str):
            raise ValueError("Every topic must be a string.")

        topic = topic.strip().lower()

        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,49}", topic):
            raise ValueError(f"Invalid GitHub topic: {topic}")

        if topic not in clean_topics:
            clean_topics.append(topic)

    if external and owned:
        raise ValueError("A repository cannot be both external and owned.")

    if external:
        fork, _ = get_or_create_fork(repo_name)
        repo = fork
    elif owned:
        repo = _get_owned_repo(repo_name)
    else:
        repo = sandbox_gh().get_repo(repo_name)

    previous = repo.get_topics()

    repo.replace_topics(*clean_topics)

    return {
        "kind": "update_topics",
        "repo": repo.full_name,
        "external": external,
        "owned": owned,
        "previous": previous,
        "updated": clean_topics,
        "note": (
            "Only your fork's topics were updated."
            if external
            else (
                "Your own repository's topics were updated."
                if owned
                else "Sandbox repository topics updated."
            )
        ),
    }

# --------------------------------------------------
# Repository metadata updates
# --------------------------------------------------

_UNSET = object()


def _validate_metadata(
    description=_UNSET,
    topics=_UNSET,
):
    """Validate editable GitHub repository metadata."""

    if description is not _UNSET:
        if description is not None and (
            not isinstance(description, str)
            or len(description) > 350
        ):
            raise ValueError(
                "Description must be text with at most 350 characters."
            )

    if topics is not _UNSET:
        if (
            not isinstance(topics, list)
            or len(topics) > 20
        ):
            raise ValueError("Topics must be a list of at most 20 items.")

        for topic in topics:
            if (
                not isinstance(topic, str)
                or not re.fullmatch(
                    r"[a-z0-9][a-z0-9-]{0,49}",
                    topic,
                )
            ):
                raise ValueError(
                    "Each topic must use lowercase letters, numbers "
                    "and hyphens, with a maximum of 50 characters."
                )

    if description is _UNSET and topics is _UNSET:
        raise ValueError("No metadata changes were provided.")


def _apply_metadata(
    repo,
    description=_UNSET,
    topics=_UNSET,
):
    """Apply validated metadata and return the previous values."""

    _validate_metadata(description, topics)

    previous = {
        "description": repo.description,
        "topics": repo.get_topics(),
    }

    if description is not _UNSET:
        repo.edit(description=description)

    if topics is not _UNSET:
        repo.replace_topics(*topics)

    return {
        "previous": previous,
        "updated": {
            "description": (
                repo.description
                if description is not _UNSET
                else previous["description"]
            ),
            "topics": (
                repo.get_topics()
                if topics is not _UNSET
                else previous["topics"]
            ),
        },
    }


def update_sandbox_metadata(
    repo_name: str,
    description=_UNSET,
    topics=_UNSET,
) -> dict:
    """Update metadata in an approved sandbox repository."""

    repo_name = _check_repo_name(repo_name)

    repo = sandbox_gh().get_repo(repo_name)

    result = _apply_metadata(
        repo,
        description=description,
        topics=topics,
    )

    return {
        "kind": "update_metadata",
        "repo": repo_name,
        "external": False,
        **result,
    }


def update_fork_metadata(
    upstream_name: str,
    description=_UNSET,
    topics=_UNSET,
) -> dict:
    """
    Update metadata on the authenticated user's fork only.
    Never changes metadata on the upstream repository.
    """

    upstream_name = _check_repo_name(upstream_name)

    client = contribution_gh()
    upstream = client.get_repo(upstream_name)

    fork, _ = get_or_create_fork(upstream_name)

    login = client.get_user().login

    if fork.owner.login.lower() != login.lower():
        raise ValueError("The fork is not owned by the authenticated user.")

    if (
        not fork.parent
        or fork.parent.full_name.lower()
        != upstream.full_name.lower()
    ):
        raise ValueError("The fork does not match the upstream repository.")

    result = _apply_metadata(
        fork,
        description=description,
        topics=topics,
    )

    return {
        "kind": "update_metadata",
        "repo": upstream_name,
        "metadata_repo": fork.full_name,
        "external": True,
        "note": (
            "Only your fork's metadata was updated. "
            "The original repository was not modified."
        ),
        **result,
    }


def undo_metadata_update(
    metadata_repo_name: str,
    previous: dict,
    external: bool = False,
    upstream_name: str | None = None,
) -> dict:
    """Restore metadata recorded before an approved update."""

    metadata_repo_name = _check_repo_name(metadata_repo_name)

    if not isinstance(previous, dict):
        raise ValueError("Invalid previous metadata.")

    description = previous.get("description")
    topics = previous.get("topics")

    if not isinstance(topics, list):
        raise ValueError("Invalid previous topics.")

    _validate_metadata(
        description=description,
        topics=topics,
    )

    if external:
        if not upstream_name:
            raise ValueError("Upstream repository is required.")

        upstream_name = _check_repo_name(upstream_name)

        client = contribution_gh()
        login = client.get_user().login

        if metadata_repo_name.split("/")[0].lower() != login.lower():
            raise ValueError("The metadata repository is not your fork.")

        upstream = client.get_repo(upstream_name)
        repo = client.get_repo(metadata_repo_name)

        if (
            not repo.parent
            or repo.parent.full_name.lower()
            != upstream.full_name.lower()
        ):
            raise ValueError("The fork does not match the upstream repository.")

    else:
        repo = sandbox_gh().get_repo(metadata_repo_name)

    repo.edit(description=description)
    repo.replace_topics(*topics)

    return {
        "status": "ok",
        "note": f"Previous metadata restored on {metadata_repo_name}.",
    }

def restore_metadata(
    repo_name: str,
    external: bool,
    description: str | None = None,
    topics: list[str] | None = None,
    owned: bool = False,
) -> dict:
    """
    Restore previous metadata.

    External repositories: restore metadata on the user's fork only.
    """

    repo_name = _check_repo_name(repo_name)

    if external and owned:
        raise ValueError("A repository cannot be both external and owned.")

    if external:
        repo, _ = get_or_create_fork(repo_name)
    elif owned:
        repo = _get_owned_repo(repo_name)
    else:
        repo = sandbox_gh().get_repo(repo_name)

    changes = []

    if description is not None:
        repo.edit(description=description or None)
        changes.append("description")

    if topics is not None:
        repo.replace_topics(*topics)
        changes.append("topics")

    return {
        "status": "ok",
        "note": "Restored previous " + " and ".join(changes) + ".",
    }

