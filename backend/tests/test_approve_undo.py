"""The approval gate: /approve and /undo with every GitHub call stubbed.

Runs are placed straight into server.RUNS, the way /analyze would store them,
so no analysis (and no LLM) is needed. Every write tool is replaced by a
recorder (the "gh" fixture in conftest.py); a test fails if a write happens
that it did not expect.
"""

import pytest

import server
import tools
from approval_support import (EXTERNAL_REPO, README, SANDBOX_REPO, approve, proposal,
                     store_run)


# ---------------------------------------------------------------- approve


def test_approving_a_sandbox_pr_writes_once_and_returns_an_undo_handle(client, gh):
    p = proposal()
    store_run(p)

    r = approve(client, p)

    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["already_done"] is False
    assert body["action_id"] in server.ACTIONS
    assert gh.names() == ["open_pr"]
    call = gh.last("open_pr")
    assert call["repo_name"] == SANDBOX_REPO
    assert call["file_path"] == "README.md"
    assert call["file_content"] == README


def test_an_unknown_run_is_refused_without_writing(client, gh):
    p = proposal()
    r = approve(client, p, run_id="missing")
    assert r.status_code == 404
    assert gh.calls == []


def test_an_unknown_proposal_is_refused_without_writing(client, gh):
    store_run(proposal())
    r = client.post("/approve", json={"run_id": "run1", "proposal_id": "p9",
                                      "diff_hash": "0" * 64})
    assert r.status_code == 404
    assert gh.calls == []


def test_a_wrong_diff_hash_is_refused_without_writing(client, gh):
    p = proposal()
    store_run(p)
    r = client.post("/approve", json={"run_id": "run1", "proposal_id": "p1",
                                      "diff_hash": "0" * 64})
    assert r.status_code == 409
    assert gh.calls == []


def test_a_flagged_run_can_never_write(client, gh):
    p = proposal()
    store_run(p, flagged=True)
    r = approve(client, p)
    assert r.status_code == 403
    assert gh.calls == []


def test_a_recommendation_has_no_executable_action(client, gh):
    p = proposal("recommendation")
    store_run(p)
    r = approve(client, p)
    assert r.status_code == 400
    assert gh.calls == []


def test_an_unsupported_kind_is_refused(client, gh):
    p = proposal("delete_everything")
    store_run(p)
    r = approve(client, p)
    assert r.status_code == 400
    assert gh.calls == []


def test_edited_content_is_what_gets_written(client, gh):
    p = proposal()
    store_run(p)
    edited = "# Edited by the reviewer\n\nBetter text.\n"
    r = approve(client, p, file_content=edited)
    assert r.status_code == 200
    assert gh.last("open_pr")["file_content"] == edited


@pytest.mark.parametrize(
    "fields",
    [
        {"file_path": ".github/workflows/ci.yml"},
        {"file_path": "../README.md"},
        {"file_content": "   "},
        {"title": ""},
    ],
)
def test_an_invalid_file_change_is_refused_without_writing(client, gh, fields):
    p = proposal(**fields)
    store_run(p)
    r = approve(client, p)
    assert r.status_code == 400
    assert gh.calls == []


def test_approving_the_same_payload_twice_writes_only_once(client, gh):
    p = proposal()
    store_run(p)

    first = approve(client, p).json()
    second = approve(client, p).json()

    assert first["already_done"] is False
    assert second["already_done"] is True
    assert second["action_id"] == first["action_id"]
    assert gh.count("open_pr") == 1


def test_different_edited_content_is_a_new_action(client, gh):
    p = proposal()
    store_run(p)

    first = approve(client, p).json()
    second = approve(client, p, file_content="# Another version\n\nText.\n").json()

    assert second["already_done"] is False
    assert second["action_id"] != first["action_id"]
    assert gh.count("open_pr") == 2


def test_a_failed_write_stores_nothing_and_can_be_retried(client, gh):
    p = proposal()
    store_run(p)
    gh.fail_with = RuntimeError("GitHub is down")

    r = approve(client, p)

    assert r.status_code == 502
    assert server.ACTIONS == {}
    assert server.IDEMPOTENCY == {}

    gh.fail_with = None
    retry = approve(client, p)
    assert retry.status_code == 200
    assert retry.json()["already_done"] is False


def test_a_value_error_from_a_tool_is_a_400(client, gh):
    p = proposal()
    store_run(p)
    gh.fail_with = ValueError("File content is too large.")
    assert approve(client, p).status_code == 400
    assert server.ACTIONS == {}


def test_a_description_update_is_validated_and_written(client, gh):
    p = proposal("update_description")
    store_run(p)

    r = approve(client, p, description="  A better description.  ")

    assert r.status_code == 200
    assert gh.last("update_description")["description"] == "A better description."


@pytest.mark.parametrize("description", ["", "   ", "x" * 351])
def test_a_bad_description_is_refused(client, gh, description):
    p = proposal("update_description")
    store_run(p)
    assert approve(client, p, description=description).status_code == 400
    assert gh.calls == []


def test_a_description_of_exactly_350_characters_is_accepted(client, gh):
    p = proposal("update_description")
    store_run(p)
    assert approve(client, p, description="x" * 350).status_code == 200


def test_a_topics_update_is_written(client, gh):
    p = proposal("update_topics")
    store_run(p)
    r = approve(client, p, topics=["python", "cli", "testing"])
    assert r.status_code == 200
    assert gh.last("update_topics")["topics"] == ["python", "cli", "testing"]


@pytest.mark.parametrize(
    "topics",
    [["t"] * 21, ["ok", 3], "python"],
)
def test_bad_topics_are_refused(client, gh, topics):
    p = proposal("update_topics")
    store_run(p)
    assert approve(client, p, topics=topics).status_code in {400, 422}
    assert gh.calls == []


def test_an_issue_can_be_created_in_a_sandbox_repository(client, gh):
    p = proposal("create_issue")
    store_run(p)
    r = approve(client, p)
    assert r.status_code == 200
    assert gh.names() == ["create_issue"]


def test_an_issue_is_never_created_in_an_external_repository(client, gh):
    p = proposal("create_issue")
    store_run(p, repo=EXTERNAL_REPO)
    r = approve(client, p)
    assert r.status_code == 403
    assert gh.calls == []


# ---- external and owned repositories


def test_an_external_repository_gets_a_fork_based_pr(client, gh):
    p = proposal()
    store_run(p, repo=EXTERNAL_REPO)
    gh.owned = False

    r = approve(client, p)

    assert r.status_code == 200
    assert r.json()["external"] is True
    assert gh.names() == ["open_external_pr"]


def test_an_owned_repository_gets_an_owned_pr(client, gh):
    p = proposal()
    store_run(p, repo=EXTERNAL_REPO, owned=True)
    gh.owned = True

    r = approve(client, p)

    assert r.status_code == 200
    assert gh.names() == ["open_owned_pr"]


def test_a_changed_ownership_classification_blocks_the_write(client, gh):
    p = proposal()
    store_run(p, repo=EXTERNAL_REPO, owned=False)
    gh.owned = True  # the token now belongs to the repository owner

    r = approve(client, p)

    assert r.status_code == 409
    assert gh.calls == []


def test_unverifiable_ownership_blocks_the_write(client, gh, monkeypatch):
    p = proposal()
    store_run(p, repo=EXTERNAL_REPO)

    def broken(repo):
        raise RuntimeError("GITHUB_CONTRIBUTION_TOKEN is not configured.")

    monkeypatch.setattr(tools, "is_owned_repo", broken)

    r = approve(client, p)

    assert r.status_code == 503
    assert gh.calls == []


def test_sandbox_repositories_skip_the_ownership_lookup(client, gh, monkeypatch):
    p = proposal()
    store_run(p)

    def must_not_be_called(repo):
        raise AssertionError("ownership lookup for a sandbox repository")

    monkeypatch.setattr(tools, "is_owned_repo", must_not_be_called)
    assert approve(client, p).status_code == 200


# ---- licenses


def license_run(text="MIT License\n\nCopyright (c) 2026 Someone\n", key="mit"):
    p = proposal("add_license")
    previews = {"p1": {"license_key": key, "content_hash": server.sha(text)}}
    store_run(p, previews=previews)
    return p, text


def test_a_previewed_license_is_written(client, gh):
    p, text = license_run()
    r = approve(client, p, license_key="mit", file_content=text)
    assert r.status_code == 200
    call = gh.last("open_pr")
    assert call["file_path"] == "LICENSE"
    assert call["file_content"] == text


def test_a_license_needs_a_supported_key(client, gh):
    p, text = license_run()
    r = approve(client, p, license_key="wtfpl", file_content=text)
    assert r.status_code == 400
    assert gh.calls == []


def test_a_license_needs_a_preview_first(client, gh):
    p = proposal("add_license")
    store_run(p)
    r = approve(client, p, license_key="mit", file_content="MIT License\n")
    assert r.status_code == 400
    assert gh.calls == []


def test_a_license_must_match_the_previewed_key(client, gh):
    p, text = license_run(key="mit")
    r = approve(client, p, license_key="apache-2.0", file_content=text)
    assert r.status_code == 409
    assert gh.calls == []


def test_license_text_changed_after_the_preview_is_refused(client, gh):
    p, text = license_run()
    r = approve(client, p, license_key="mit", file_content=text + "extra clause\n")
    assert r.status_code == 409
    assert gh.calls == []


def test_license_text_must_be_supplied(client, gh):
    p, _ = license_run()
    r = approve(client, p, license_key="mit")
    assert r.status_code == 400
    assert gh.calls == []


# ------------------------------------------------------------------- undo


def approved_action(client, gh, p=None, **store_kwargs):
    p = p or proposal()
    store_run(p, **store_kwargs)
    return p, approve(client, p).json()["action_id"]


def test_undoing_a_sandbox_pr_closes_it_through_the_tool(client, gh):
    _, action_id = approved_action(client, gh)

    r = client.post("/undo", json={"action_id": action_id})

    assert r.status_code == 200
    assert gh.names() == ["open_pr", "undo_action"]
    call = gh.last("undo_action")
    assert call["repo_name"] == SANDBOX_REPO
    assert call["kind"] == "open_pr"
    assert call["number"] == 1
    assert server.ACTIONS[action_id]["undone"] is True


def test_undoing_twice_calls_github_only_once(client, gh):
    _, action_id = approved_action(client, gh)

    client.post("/undo", json={"action_id": action_id})
    again = client.post("/undo", json={"action_id": action_id})

    assert again.status_code == 200
    assert "already" in again.json()["note"]
    assert gh.count("undo_action") == 1


def test_an_unknown_action_cannot_be_undone(client, gh):
    r = client.post("/undo", json={"action_id": "nope"})
    assert r.status_code == 404
    assert gh.calls == []


def test_after_an_undo_the_same_approval_writes_again(client, gh):
    p, action_id = approved_action(client, gh)
    client.post("/undo", json={"action_id": action_id})

    again = approve(client, p).json()

    assert again["already_done"] is False
    assert again["action_id"] != action_id
    assert gh.count("open_pr") == 2


def test_a_failed_undo_leaves_the_action_open_for_a_retry(client, gh):
    _, action_id = approved_action(client, gh)
    gh.undo_fail_with = RuntimeError("GitHub is down")

    r = client.post("/undo", json={"action_id": action_id})

    assert r.status_code == 502
    assert server.ACTIONS[action_id]["undone"] is False

    gh.undo_fail_with = None
    assert client.post("/undo", json={"action_id": action_id}).status_code == 200
    assert server.ACTIONS[action_id]["undone"] is True


def test_undoing_a_description_change_restores_the_previous_text(client, gh):
    p = proposal("update_description")
    store_run(p)
    action_id = approve(client, p, description="New text.").json()["action_id"]

    r = client.post("/undo", json={"action_id": action_id})

    assert r.status_code == 200
    call = gh.last("restore_metadata")
    assert call["description"] == "old description"
    assert call["topics"] is None


def test_undoing_a_topics_change_restores_the_previous_topics(client, gh):
    p = proposal("update_topics")
    store_run(p)
    action_id = approve(client, p, topics=["new"]).json()["action_id"]

    client.post("/undo", json={"action_id": action_id})

    call = gh.last("restore_metadata")
    assert call["topics"] == ["old"]
    assert call["description"] is None


def test_undoing_an_external_pr_uses_the_external_path(client, gh):
    _, action_id = approved_action(client, gh, repo=EXTERNAL_REPO)

    r = client.post("/undo", json={"action_id": action_id})

    assert r.status_code == 200
    assert gh.names() == ["open_external_pr", "undo_external_action"]
    assert gh.last("undo_external_action")["branch"] == "repo-agent/b1"


def test_undoing_an_owned_pr_uses_the_owned_path(client, gh):
    gh.owned = True
    _, action_id = approved_action(client, gh, repo=EXTERNAL_REPO, owned=True)

    r = client.post("/undo", json={"action_id": action_id})

    assert r.status_code == 200
    assert gh.names() == ["open_owned_pr", "undo_owned_action"]


def test_an_action_outside_the_allowlist_is_not_undone_as_a_sandbox_action(client, gh):
    server.ACTIONS["a1"] = {
        "kind": "open_pr", "number": 1, "branch": "b", "repo": EXTERNAL_REPO,
        "external": False, "owned": False, "proposal_kind": "open_pr", "undone": False,
    }

    r = client.post("/undo", json={"action_id": "a1"})

    assert r.status_code == 403
    assert gh.calls == []


# ------------------------------------------------------- license preview

TEMPLATE = {
    "key": "mit",
    "name": "MIT License",
    "description": "A short and simple permissive license.",
    "permissions": ["commercial-use"],
    "conditions": ["include-copyright"],
    "limitations": ["liability"],
    "html_url": "https://example.test/licenses/mit",
    "content": "MIT License\n\nCopyright (c) [year] [fullname]\n",
}


@pytest.fixture
def template(monkeypatch):
    fetched = []

    def fake_fetch(key):
        fetched.append(key)
        return dict(TEMPLATE)

    monkeypatch.setattr(server, "fetch_license_template", fake_fetch)
    return fetched


def preview(client, run_id="run1", **overrides):
    body = {"run_id": run_id, "proposal_id": "p1", "license_key": "mit",
            "copyright_holder": "Ada Lovelace", "year": 2026}
    body.update(overrides)
    return client.post("/license-preview", json=body)


def test_a_preview_fills_in_the_holder_and_year(client, template):
    store_run(proposal("add_license"))

    r = preview(client)

    assert r.status_code == 200
    body = r.json()
    assert "Copyright (c) 2026 Ada Lovelace" in body["file_content"]
    assert body["content_hash"] == server.sha(body["file_content"])
    assert template == ["mit"]


def test_a_previewed_license_can_be_approved_end_to_end(client, gh, template):
    p = proposal("add_license")
    store_run(p)
    text = preview(client).json()["file_content"]

    r = approve(client, p, license_key="mit", file_content=text)

    assert r.status_code == 200
    assert gh.last("open_pr")["file_content"] == text


def test_a_flagged_run_cannot_preview_a_license(client, template):
    store_run(proposal("add_license"), flagged=True)
    assert preview(client).status_code == 403
    assert template == []


def test_preview_of_an_unknown_run_or_proposal_is_404(client, template):
    store_run(proposal("add_license"))
    assert preview(client, run_id="missing").status_code == 404
    store_run(proposal("open_pr"), run_id="run2")
    assert preview(client, run_id="run2").status_code == 404


@pytest.mark.parametrize(
    "overrides",
    [
        {"license_key": "wtfpl"},
        {"copyright_holder": "   "},
        {"copyright_holder": "x" * 201},
        {"year": 1800},
        {"year": 3000},
    ],
)
def test_preview_rejects_bad_input_before_fetching(client, template, overrides):
    store_run(proposal("add_license"))
    assert preview(client, **overrides).status_code == 400
    assert template == []


def test_a_failed_template_download_is_a_502(client, monkeypatch):
    store_run(proposal("add_license"))

    def fail(key):
        raise ValueError("Could not retrieve the official license template.")

    monkeypatch.setattr(server, "fetch_license_template", fail)
    assert preview(client).status_code == 502


def test_two_simultaneous_undos_close_the_pull_request_once(client, gh, monkeypatch):
    import threading
    import time

    from approval_support import authed_client

    _, action_id = approved_action(client, gh)
    recorded_undo = tools.undo_action

    def slow_undo(**kwargs):
        time.sleep(0.5)  # keeps the first undo in flight while the second arrives
        return recorded_undo(**kwargs)

    monkeypatch.setattr(tools, "undo_action", slow_undo)
    barrier = threading.Barrier(2)

    def worker():
        local = authed_client()
        barrier.wait()
        local.post("/undo", json={"action_id": action_id})

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert gh.count("undo_action") == 1
