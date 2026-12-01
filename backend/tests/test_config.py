"""Sandbox settings come from the environment, and from nowhere else."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import config
import seed_sandbox
import server
import tools

BACKEND = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- reading

def test_no_sandbox_organisation_is_the_default():
    assert config.sandbox_org({}) == ""


def test_the_organisation_is_trimmed_and_lowercased():
    assert config.sandbox_org({"SANDBOX_ORG": "  My-Org \n"}) == "my-org"


def test_the_token_has_a_current_and_an_older_name():
    assert config.sandbox_token({}) == ""
    assert config.sandbox_token({"SANDBOX_TOKEN": "old"}) == "old"
    assert config.sandbox_token({"GITHUB_SANDBOX_TOKEN": "new"}) == "new"
    assert config.sandbox_token({"GITHUB_SANDBOX_TOKEN": "new", "SANDBOX_TOKEN": "old"}) == "new"
    assert config.sandbox_token({"GITHUB_SANDBOX_TOKEN": " ", "SANDBOX_TOKEN": "old"}) == "old"


def test_the_functions_read_the_process_environment_by_default(monkeypatch):
    monkeypatch.setenv("SANDBOX_ORG", "Env-Org")
    monkeypatch.delenv("GITHUB_SANDBOX_TOKEN")
    monkeypatch.setenv("SANDBOX_TOKEN", "env-token")

    assert config.sandbox_org() == "env-org"
    assert config.sandbox_token() == "env-token"


# ---------------------------------------------------------------- the backend

def test_the_backend_uses_the_configured_organisation(monkeypatch):
    monkeypatch.setattr(server, "SANDBOX_ORG", "my-org")

    assert server.is_allowed_repo("my-org/no-license")
    assert server.is_allowed_repo("MY-ORG/Perfect-Repo")
    assert not server.is_allowed_repo("other-org/no-license")
    assert not server.is_allowed_repo("my-org/anything-else")


def test_without_an_organisation_no_repository_is_a_sandbox_repository(monkeypatch):
    monkeypatch.setattr(server, "SANDBOX_ORG", "")

    for name in config.SANDBOX_REPO_NAMES:
        assert not server.is_allowed_repo(f"/{name}")
        assert not server.is_allowed_repo(f"owner/{name}")


def test_the_allowed_repositories_are_the_seeded_ones():
    assert server.ALLOWED_REPOS == set(config.SANDBOX_REPO_NAMES)
    assert {seed["name"] for seed in seed_sandbox.SEEDS} == set(config.SANDBOX_REPO_NAMES)


@pytest.mark.parametrize("variable", ["GITHUB_SANDBOX_TOKEN", "SANDBOX_TOKEN"])
def test_the_sandbox_client_accepts_either_token_name(monkeypatch, variable):
    seen = []
    monkeypatch.setattr(tools, "Github", lambda auth: seen.append(auth.token) or "client")
    monkeypatch.setattr(tools, "_sandbox_gh", None)
    monkeypatch.delenv("GITHUB_SANDBOX_TOKEN")
    monkeypatch.setenv(variable, "the-token")

    assert tools.sandbox_gh() == "client"
    assert seen == ["the-token"]


def test_the_sandbox_client_needs_a_token(monkeypatch):
    monkeypatch.setattr(tools, "_sandbox_gh", None)
    monkeypatch.delenv("GITHUB_SANDBOX_TOKEN")
    monkeypatch.delenv("SANDBOX_TOKEN", raising=False)

    with pytest.raises(RuntimeError, match="GITHUB_SANDBOX_TOKEN"):
        tools.sandbox_gh()


# ---------------------------------------------------------------- seeding

def test_the_seed_script_refuses_to_run_without_an_organisation(monkeypatch):
    monkeypatch.delenv("SANDBOX_ORG")
    monkeypatch.setattr("sys.argv", ["seed_sandbox.py", "--yes"])

    with pytest.raises(SystemExit, match="SANDBOX_ORG is not set"):
        seed_sandbox.main()


def test_the_seed_script_refuses_to_run_without_a_token(monkeypatch):
    monkeypatch.delenv("GITHUB_SANDBOX_TOKEN")
    monkeypatch.delenv("SANDBOX_TOKEN", raising=False)
    monkeypatch.setattr("sys.argv", ["seed_sandbox.py", "--yes"])

    with pytest.raises(SystemExit, match="TOKEN"):
        seed_sandbox.main()


def test_the_seed_script_asks_for_the_organisation_name_before_deleting(monkeypatch):
    monkeypatch.setenv("SANDBOX_ORG", "My-Org")
    monkeypatch.setattr("sys.argv", ["seed_sandbox.py"])
    monkeypatch.setattr("builtins.input", lambda prompt: "some-other-org")
    monkeypatch.setattr(seed_sandbox, "Github", lambda auth: pytest.fail("must not connect"))

    with pytest.raises(SystemExit, match="Cancelled"):
        seed_sandbox.main()


def test_seeded_files_name_the_configured_organisation_and_no_other():
    written = []

    class FakeRepo:
        """Starts with the README that auto_init creates, like a new repository."""

        full_name = "my-org/x"

        def __init__(self):
            self.files = {"README.md": ""}

        def get_contents(self, path):
            from github import GithubException

            if path not in self.files:
                raise GithubException(404, {}, {})
            return SimpleNamespace(sha="sha")

        def create_file(self, path, message, content):
            self.files[path] = content
            written.append(content)

        def update_file(self, path, message, content, sha):
            self.files[path] = content
            written.append(content)

        def delete_file(self, path, message, sha):
            del self.files[path]

        def replace_topics(self, topics):
            pass

    fake_org = SimpleNamespace(login="my-org", create_repo=lambda name, **kw: FakeRepo())

    for seed in seed_sandbox.SEEDS:
        seed_sandbox.seed_one(fake_org, seed)

    text = "\n".join(written)

    assert "Copyright (c) 2026 my-org" in text
    assert "my-org/perfect-repo" in text
    assert seed_sandbox.ORG_PLACEHOLDER not in text
    assert "akrem" not in text


# ---------------------------------------------------------------- no personal names in code

def test_no_personal_organisation_or_old_token_name_is_hard_coded():
    modules = [p for p in BACKEND.glob("*.py")]
    assert modules, "no backend modules found"

    for path in modules:
        source = path.read_text(encoding="utf-8")
        assert "akrem" not in source.lower(), f"{path.name} names a personal organisation"

    # SANDBOX_TOKEN is read in one place only.
    readers = [
        p.name for p in modules
        if re.search(r"""["']SANDBOX_TOKEN["']""", p.read_text(encoding="utf-8"))
    ]
    assert readers == ["config.py"]


# ---------------------------------------------------------------- the database file

def test_the_database_defaults_to_the_backend_folder_whatever_the_working_folder(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    path = Path(config.db_path({}))

    assert path.is_absolute()
    assert path == BACKEND / "logs.db"


def test_the_database_path_can_be_set():
    assert config.db_path({"REPO_DB_PATH": " /data/repo.db "}) == "/data/repo.db"


def test_the_event_log_is_written_to_the_configured_database(agent_db):
    import sqlite3

    import agent

    agent.log("run-1", "tool", "read_readme", {}, {"ok": True}, 5)

    con = sqlite3.connect(agent_db)
    assert con.execute("SELECT run_id, name FROM events").fetchall() == [("run-1", "read_readme")]
    con.close()
