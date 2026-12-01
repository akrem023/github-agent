"""The per-kind approval handlers in approval.py.

Most of this is covered through /approve in test_approve_undo.py. These tests
cover what that route cannot easily reach: what makes two approvals "the
same" for idempotency, and which flags each kind of write receives.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import approval
import tools
from approval_support import EXTERNAL_REPO, SANDBOX_REPO, approve, proposal, store_run


def body(**fields):
    base = {"file_content": None, "description": None, "topics": None,
            "license_key": None, "proposal_id": "p1"}
    base.update(fields)
    return SimpleNamespace(**base)


# ---------------------------------------------------- what was approved


def test_a_value_in_the_request_wins_over_the_proposal():
    p = proposal("update_description")
    approved = approval.approved_values(body(description="Mine."), p)
    assert approved.description == "Mine."


def test_the_proposal_is_used_when_the_request_has_no_value():
    p = proposal("update_description")
    approved = approval.approved_values(body(), p)
    assert approved.description == "A short description."


# ------------------------------------------------------ idempotency keys


def key(p, approved, license_key=None, repo=SANDBOX_REPO, proposal_id="p1"):
    return approval.idempotency_key(repo, proposal_id, p, approved, license_key)


def test_the_same_approval_gives_the_same_key():
    p = proposal("update_topics")
    a = approval.Approved(topics=["a", "b"])
    assert key(p, a) == key(p, approval.Approved(topics=["a", "b"]))


def test_other_topics_give_another_key():
    p = proposal("update_topics")
    assert key(p, approval.Approved(topics=["a"])) != key(p, approval.Approved(topics=["b"]))


def test_another_description_gives_another_key():
    p = proposal("update_description")
    assert (key(p, approval.Approved(description="one"))
            != key(p, approval.Approved(description="two")))


def test_other_file_content_gives_another_key():
    p = proposal()
    assert key(p, approval.Approved(content="a")) != key(p, approval.Approved(content="b"))


def test_another_license_gives_another_key_even_for_the_same_text():
    p = proposal("add_license")
    a = approval.Approved(content="text")
    assert key(p, a, "mit") != key(p, a, "apache-2.0")


def test_another_repository_or_proposal_gives_another_key():
    p = proposal()
    a = approval.Approved(content="text")
    assert key(p, a) != key(p, a, repo=EXTERNAL_REPO)
    assert key(p, a) != key(p, a, proposal_id="p2")


def test_values_that_do_not_belong_to_the_kind_do_not_change_the_key():
    p = proposal("update_topics")
    assert (key(p, approval.Approved(topics=["a"], description="x"))
            == key(p, approval.Approved(topics=["a"], description="y")))


def test_editing_topics_and_approving_again_is_a_new_action(client, gh):
    p = proposal("update_topics")
    store_run(p)

    first = approve(client, p, topics=["one"]).json()
    second = approve(client, p, topics=["two"]).json()

    assert second["already_done"] is False
    assert second["action_id"] != first["action_id"]
    assert gh.count("update_topics") == 2


def test_editing_the_description_and_approving_again_is_a_new_action(client, gh):
    p = proposal("update_description")
    store_run(p)

    first = approve(client, p, description="One.").json()
    second = approve(client, p, description="Two.").json()

    assert second["already_done"] is False
    assert second["action_id"] != first["action_id"]
    assert gh.count("update_description") == 2


# ------------------------------------------------------------ validators


def test_a_topic_that_is_not_a_string_is_refused_by_the_validator():
    p = proposal("update_topics")
    approved = approval.Approved(topics=["fine", 3])
    with pytest.raises(HTTPException) as refused:
        approval.validate("update_topics", body(), {}, p, approved, True)
    assert refused.value.status_code == 400


def test_an_unknown_kind_is_refused():
    with pytest.raises(HTTPException) as refused:
        approval.validate("delete_repo", body(), {}, {}, approval.Approved(), True)
    assert refused.value.status_code == 400


def test_issues_are_refused_outside_the_sandbox():
    p = proposal("create_issue")
    with pytest.raises(HTTPException) as refused:
        approval.validate("create_issue", body(), {}, p, approval.Approved(), False)
    assert refused.value.status_code == 403


# ------------------------------------------------------------- executors


@pytest.mark.parametrize(
    "sandbox, owned, expected",
    [(True, False, "open_pr"), (False, True, "open_owned_pr"),
     (False, False, "open_external_pr")],
)
@pytest.mark.parametrize("kind", ["open_pr", "add_license"])
def test_a_file_proposal_goes_to_the_write_path_for_its_repository(
        gh, kind, sandbox, owned, expected):
    p = proposal(kind)

    approval.execute(SANDBOX_REPO, p, approval.Approved(content="text"), sandbox, owned)

    assert gh.names() == [expected]
    call = gh.last(expected)
    assert call["file_content"] == "text"
    assert call["file_path"] == ("LICENSE" if kind == "add_license" else "README.md")


@pytest.mark.parametrize(
    "sandbox, owned, external",
    [(True, False, False), (False, True, False), (False, False, True)],
)
def test_metadata_writes_are_told_whether_the_repository_is_external(
        gh, sandbox, owned, external):
    description = proposal("update_description")
    topics = proposal("update_topics")

    approval.execute(SANDBOX_REPO, description, approval.Approved(description="d"),
                     sandbox, owned)
    approval.execute(SANDBOX_REPO, topics, approval.Approved(topics=["t"]),
                     sandbox, owned)

    for name in ("update_description", "update_topics"):
        call = gh.last(name)
        assert call["external"] is external
        assert call["owned"] is owned


def test_an_issue_is_created_with_the_proposals_title_and_body(gh):
    p = proposal("create_issue")

    approval.execute(SANDBOX_REPO, p, approval.Approved(), True, False)

    call = gh.last("create_issue")
    assert (call["title"], call["body"]) == (p["title"], p["body"])


def test_the_write_functions_are_looked_up_when_called(monkeypatch):
    """Replacing a write function in tools.py must take effect immediately."""
    seen = []
    monkeypatch.setattr(tools, "create_issue", lambda **kw: seen.append(kw) or {})

    approval.execute(SANDBOX_REPO, proposal("create_issue"), approval.Approved(), True, False)

    assert len(seen) == 1


# ------------------------------------------------------------------ undo


def stored(proposal_kind, **fields):
    action = {"repo": SANDBOX_REPO, "kind": "open_pr", "proposal_kind": proposal_kind,
              "number": 7, "branch": "repo-agent/b7", "head_repo": SANDBOX_REPO}
    action.update(fields)
    return action


def test_a_description_that_was_empty_is_restored_as_empty_text(gh):
    action = stored("update_description", kind="update_description", previous=None)

    approval.undo_on_github(action, True)

    call = gh.last("restore_metadata")
    assert call["description"] == ""
    assert call["topics"] is None


def test_topics_that_were_never_recorded_are_restored_as_an_empty_list(gh):
    action = stored("update_topics", kind="update_topics")

    approval.undo_on_github(action, True)

    call = gh.last("restore_metadata")
    assert call["topics"] == []
    assert call["description"] is None


def test_a_metadata_change_is_not_undone_on_a_repository_that_is_neither_sandbox_nor_owned(gh):
    action = stored("update_description", kind="update_description", previous="old",
                    repo=EXTERNAL_REPO)

    with pytest.raises(HTTPException) as refused:
        approval.undo_on_github(action, False)

    assert refused.value.status_code == 403
    assert gh.calls == []


@pytest.mark.parametrize("flag", ["external", "owned"])
def test_a_metadata_change_on_an_external_or_owned_repository_is_undone(gh, flag):
    action = stored("update_description", kind="update_description", previous="old",
                    repo=EXTERNAL_REPO, **{flag: True})

    approval.undo_on_github(action, False)

    call = gh.last("restore_metadata")
    assert call["description"] == "old"
    assert call[flag] is True


def test_a_sandbox_pull_request_is_undone_with_its_kind_and_branch(gh):
    approval.undo_on_github(stored("open_pr"), True)

    call = gh.last("undo_action")
    assert call["kind"] == "open_pr"
    assert call["number"] == 7
    assert call["branch"] == "repo-agent/b7"


def test_an_action_on_a_repository_outside_the_sandbox_is_not_undone_as_a_sandbox_action(gh):
    with pytest.raises(HTTPException) as refused:
        approval.undo_on_github(stored("open_pr", repo=EXTERNAL_REPO), False)

    assert refused.value.status_code == 403
    assert gh.calls == []
