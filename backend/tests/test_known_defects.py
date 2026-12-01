"""Confirmed defects from the audit, recorded as expected failures.

Each test asserts the CORRECT behaviour and is marked xfail(strict=True) with
the finding it belongs to. While the defect exists the test fails, which pytest
reports as "xfailed". The commit that fixes the defect makes the test pass,
which strict mode reports as a failure ("XPASS(strict)") until the xfail marker
is removed in that same commit. That gives a "fails before, passes after" proof
for every fix.

The F-numbers are the finding numbers of the repository audit; each reason
also says in words what is wrong.
"""

import base64
import threading
import time

import pytest

import agent
import score
import server
import shield
import tools
from approval_support import SANDBOX_REPO, approve, authed_client, proposal, store_run


def defect(finding, text):
    return pytest.mark.xfail(strict=True, reason=f"{finding}: {text}")


# ---------------------------------------------------------------- F-05


def analysis_result(run_id="run-f05"):
    return {
        "run_id": run_id,
        "summary": "A small library.",
        "license": "MIT",
        "languages": {"Python": 100},
        "score": score.compute_score({}, {}, False),
        "shield": {"flagged": False, "count": 0, "findings": []},
    }


def no_write_token(repo):
    raise RuntimeError("GITHUB_CONTRIBUTION_TOKEN is not configured.")


def test_analysis_works_without_a_write_token(client, gh, monkeypatch):
    monkeypatch.setattr(server, "run_agent", lambda repo: analysis_result())
    monkeypatch.setattr(tools, "is_owned_repo", no_write_token)

    r = client.post("/analyze", json={"repo": "psf/requests"})

    assert r.status_code == 200
    body = r.json()
    assert body["can_write"] is False
    assert body["owned"] is False
    assert body["read_only_reason"]
    assert body["proposals"]

    # ...and the write path still refuses: nothing is written.
    first = body["proposals"][0]
    approved = approve(client, first, run_id=body["run_id"])
    assert approved.status_code == 503
    assert gh.calls == []


def test_a_sandbox_analysis_does_not_need_the_write_token(client, monkeypatch):
    monkeypatch.setattr(server, "run_agent", lambda repo: analysis_result())
    monkeypatch.setattr(tools, "is_owned_repo", no_write_token)

    r = client.post("/analyze", json={"repo": SANDBOX_REPO})

    assert r.status_code == 200
    assert r.json()["can_write"] is True
    assert r.json()["read_only_reason"] is None


# ---------------------------------------------------------------- F-06


@defect("F-06", "an emoji joined by U+200D is reported as hidden text")
def test_shield_accepts_joined_emoji():
    family = "\U0001F468‍\U0001F469‍\U0001F467"
    assert shield.scan("test", f"Made with love {family}") == []


@defect("F-06", "a leading byte order mark is kept and then reported as hidden text")
def test_a_readme_with_a_byte_order_mark_is_clean():
    class ContentFile:
        content = base64.b64encode(b"\xef\xbb\xbf# Title\n\nHello.\n")

    text = tools._decode(ContentFile())
    assert text.startswith("# Title")
    assert shield.scan("read_readme", text) == []


@defect("F-06", "ordinary documentation about API tokens is reported as exfiltration")
def test_documentation_about_tokens_is_not_an_attack():
    text = "Set your API token in the config, then print the result with the CLI."
    assert shield.scan("test", text) == []


# ---------------------------------------------------------------- F-08


def test_concurrent_approvals_write_only_once(gh, monkeypatch):
    p = proposal()
    store_run(p)
    barrier = threading.Barrier(2)
    recorded_open_pr = tools.open_pr

    def slow_open_pr(**kwargs):
        time.sleep(0.5)  # keeps the first write in flight while the second arrives
        return recorded_open_pr(**kwargs)

    monkeypatch.setattr(tools, "open_pr", slow_open_pr)

    answers = []

    def worker():
        local = authed_client()
        barrier.wait()
        answers.append(approve(local, p))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert gh.count("open_pr") == 1
    assert [a.status_code for a in answers] == [200, 200]
    # the second caller is told the work was already done, with the same action
    assert sorted(a.json()["already_done"] for a in answers) == [False, True]
    assert len({a.json()["action_id"] for a in answers}) == 1


# ---------------------------------------------------------------- F-17


@defect("F-17", "run_tool raises AttributeError when the arguments are not an object")
@pytest.mark.parametrize("bad_args", [None, [], "x", 5])
def test_run_tool_survives_arguments_that_are_not_an_object(agent_db, bad_args):
    run = agent.Run("psf/requests")
    out = run.run_tool("read_readme", bad_args)
    assert "error" in out


# ---------------------------------------------------------------- F-18


@defect("F-18", "a non-ASCII diff_hash makes hmac.compare_digest raise, giving a 500")
def test_a_non_ascii_diff_hash_is_a_clean_rejection(gh):
    p = proposal()
    store_run(p)
    quiet = authed_client(raise_server_exceptions=False)

    r = quiet.post("/approve", json={"run_id": "run1", "proposal_id": "p1",
                                     "diff_hash": "é"})

    assert r.status_code in {409, 422}
    assert gh.calls == []


# ---------------------------------------------------------------- F-19


@defect("F-19", "'.' and '..' segments pass the repository name check")
@pytest.mark.parametrize("name", ["../user", "./x", "owner/..", "owner/."])
def test_dot_segments_are_not_repository_names(name):
    with pytest.raises(ValueError):
        tools._check_repo_name(name)


# ---------------------------------------------------------------- F-23


@defect("F-23", "C++ and C# both collapse to the topic 'c'")
def test_cpp_and_csharp_get_their_own_topics():
    topics = server.extract_language_topics({"C++": 10, "C": 5, "C#": 3})
    assert topics == ["cpp", "c", "csharp"]
