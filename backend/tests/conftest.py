"""Shared setup for the offline test suite.

Nothing in this suite may reach a real service:

* fake credentials are set before the application modules are imported
  (agent.py refuses to import without GROQ_API_KEY);
* the values are forced, not defaulted, so a developer's real backend/.env
  can never leak real tokens into a test run;
* every network connection except loopback is refused.
"""

import os
import socket

FAKE_ENV = {
    "GROQ_API_KEY": "test-groq-key",
    "GITHUB_TOKEN": "test-read-token",
    "GITHUB_SANDBOX_TOKEN": "test-sandbox-token",
    "GITHUB_CONTRIBUTION_TOKEN": "test-contribution-token",
    "SANDBOX_ORG": "test-sandbox-org",
    "REPO_API_TOKEN": "test-api-token",
}
os.environ.update(FAKE_ENV)

import pytest  # noqa: E402

LOOPBACK = {"127.0.0.1", "::1", "localhost", ""}


def _is_local(address, family=None) -> bool:
    if family == getattr(socket, "AF_UNIX", None):
        return True
    host = address[0] if isinstance(address, tuple) else address
    return host in LOOPBACK


@pytest.fixture(autouse=True, scope="session")
def block_network():
    """Fail loudly if any test tries to leave the machine."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def refuse(what):
        raise RuntimeError(f"Network access is blocked in tests ({what}).")

    def connect(self, address):
        if not _is_local(address, self.family):
            refuse(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        if not _is_local(address, self.family):
            refuse(address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if host not in LOOPBACK and host is not None:
            refuse(host)
        return real_getaddrinfo(host, *args, **kwargs)

    patch = pytest.MonkeyPatch()
    patch.setattr(socket.socket, "connect", connect)
    patch.setattr(socket.socket, "connect_ex", connect_ex)
    patch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    patch.undo()


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Every test gets its own empty database, never the developer's logs.db."""
    path = str(tmp_path / "logs.db")
    monkeypatch.setenv("REPO_DB_PATH", path)
    return path


@pytest.fixture
def agent_db(isolated_db):
    """The throwaway database, with the agent's event table created."""
    import agent

    agent.init_db()
    return isolated_db


# ---------------------------------------------------------------------------
# Fixtures for the approval-gate tests (see approval_support.py)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def clean_state():
    """Every test starts and ends with no runs, actions, keys or rate-limit hits."""
    import server

    for store in (server.RUNS, server.ACTIONS, server.IDEMPOTENCY, server.HITS):
        store.clear()
    yield
    for store in (server.RUNS, server.ACTIONS, server.IDEMPOTENCY, server.HITS):
        store.clear()


@pytest.fixture
def client():
    """A test client that carries the shared secret, like the extension does."""
    from approval_support import authed_client

    return authed_client()


@pytest.fixture
def gh(monkeypatch):
    """Replace every GitHub write/undo tool with a recorder."""
    import tools
    from approval_support import Recorder

    rec = Recorder()
    for name in ("open_pr", "open_owned_pr", "open_external_pr", "create_issue",
                 "update_description", "update_topics"):
        monkeypatch.setattr(tools, name, lambda _n=name, **kw: rec._write(_n, **kw))
    for name in ("undo_action", "undo_owned_action", "undo_external_action",
                 "restore_metadata"):
        monkeypatch.setattr(tools, name, lambda _n=name, **kw: rec._undo(_n, **kw))
    monkeypatch.setattr(tools, "is_owned_repo", lambda repo: rec.owned)
    return rec
