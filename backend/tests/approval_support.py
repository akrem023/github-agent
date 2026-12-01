"""Helpers shared by the approve/undo tests and the known-defect tests."""

from fastapi.testclient import TestClient

import proposals
import server

AUTH = {"X-Repo-Token": "test-api-token"}


def authed_client(**kwargs):
    """A client that sends the shared secret on every request."""
    return TestClient(server.app, headers=AUTH, **kwargs)


SANDBOX_REPO = f"{server.SANDBOX_ORG}/no-license"
EXTERNAL_REPO = "someone/their-project"
README = "# Project\n\nA useful project with a real README.\n"


class Recorder:
    """Stands in for the write functions of tools.py and records each call."""

    def __init__(self):
        self.calls = []
        self.owned = False  # what tools.is_owned_repo answers
        self.fail_with = None  # exception raised by the next write, if set
        self.undo_fail_with = None

    def _write(self, name, **kwargs):
        self.calls.append((name, kwargs))
        if self.fail_with is not None:
            raise self.fail_with
        number = len([c for c in self.calls if c[0] == name])
        repo = kwargs["repo_name"]
        if name in {"open_pr", "open_owned_pr", "open_external_pr"}:
            return {
                "kind": "open_pr",
                "number": number,
                "url": f"https://example.test/{repo}/pull/{number}",
                "branch": f"repo-agent/b{number}",
                "head_repo": repo,
                "external": name == "open_external_pr",
                "owned": name == "open_owned_pr",
            }
        if name == "create_issue":
            return {"kind": "create_issue", "number": number,
                    "url": f"https://example.test/{repo}/issues/{number}"}
        if name == "update_description":
            return {"kind": "update_description", "previous": "old description",
                    "external": kwargs["external"], "owned": kwargs["owned"]}
        if name == "update_topics":
            return {"kind": "update_topics", "previous": ["old"],
                    "external": kwargs["external"], "owned": kwargs["owned"]}
        raise AssertionError(f"unexpected write tool {name}")

    def _undo(self, name, **kwargs):
        self.calls.append((name, kwargs))
        if self.undo_fail_with is not None:
            raise self.undo_fail_with
        return {"status": "ok", "note": f"{name} done"}

    def names(self):
        return [name for name, _ in self.calls]

    def count(self, name):
        return self.names().count(name)

    def last(self, name):
        return [kw for n, kw in self.calls if n == name][-1]


def proposal(kind="open_pr", pid="p1", **fields):
    base = {"id": pid, "kind": kind, "title": "Improve the repository",
            "body": "Why this helps."}
    if kind == "open_pr":
        base.update(file_path="README.md", file_content=README)
    if kind == "update_description":
        base.update(suggested_description="A short description.")
    if kind == "update_topics":
        base.update(suggested_topics=["python", "cli"])
    if kind == "add_license":
        base.update(file_path="LICENSE")
    base.update(fields)
    return proposals.proposal_response(base)


def store_run(*proposals, repo=SANDBOX_REPO, run_id="run1", flagged=False,
              owned=False, previews=None):
    server.RUNS[run_id] = {
        "repo": repo,
        "proposals": {p["id"]: p for p in proposals},
        "shield_flagged": flagged,
        "owned": owned,
        "license_previews": previews or {},
    }
    return run_id


def approve(client, p, run_id="run1", **extra):
    body = {"run_id": run_id, "proposal_id": p["id"], "diff_hash": p["diff_hash"]}
    body.update(extra)
    return client.post("/approve", json=body)
