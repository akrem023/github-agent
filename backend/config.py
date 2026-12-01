"""Settings read from the environment, in one place.

The sandbox is an organisation of demo repositories where the backend may
write after approval. Nothing about it is built into the code: it is set by
these variables.

    SANDBOX_ORG           The organisation that holds the sandbox repositories.
                          Not set by default, which turns the sandbox off.
    GITHUB_SANDBOX_TOKEN  A token with write access to that organisation.
    SANDBOX_TOKEN         The older name of GITHUB_SANDBOX_TOKEN. Still accepted.

    REPO_DB_PATH          The SQLite file for the event log and the approval state.
                          Default: logs.db in the backend folder, whichever folder
                          the server is started from.

The functions take the environment as an argument so that tests can pass their
own. By default they read os.environ when they are called.
"""

import os
from collections.abc import Mapping
from pathlib import Path

# The demo repositories the sandbox holds. seed_sandbox.py creates exactly
# these, and the backend writes to no other repository in the sandbox
# organisation.
SANDBOX_REPO_NAMES = (
    "no-license",
    "no-readme",
    "bare-minimum",
    "perfect-repo",
    "poisoned-readme",
    "poisoned-deps",
    "poisoned-description",
)


def sandbox_org(env: Mapping[str, str] | None = None) -> str:
    """The sandbox organisation, lowercase, or "" when none is set."""

    env = os.environ if env is None else env

    return env.get("SANDBOX_ORG", "").strip().lower()


def sandbox_token(env: Mapping[str, str] | None = None) -> str:
    """The sandbox write token, or "" when none is set."""

    env = os.environ if env is None else env

    return (
        env.get("GITHUB_SANDBOX_TOKEN", "").strip()
        or env.get("SANDBOX_TOKEN", "").strip()
    )


def db_path(env: Mapping[str, str] | None = None) -> str:
    """The SQLite file for the event log and the approval state."""

    env = os.environ if env is None else env

    return (
        env.get("REPO_DB_PATH", "").strip()
        or str(Path(__file__).resolve().parent / "logs.db")
    )
