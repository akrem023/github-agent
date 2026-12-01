"""Bounds on request size, request rate and stored state."""

import pytest
from fastapi.testclient import TestClient

import server
from fake_analysis import analysis_result
from approval_support import approve, authed_client, proposal, store_run

# ---------------------------------------------------------------- sizes


@pytest.mark.parametrize(
    "path, body",
    [
        ("/analyze", {"repo": "a/" + "b" * 200}),
        ("/approve", {"run_id": "r" * 65, "proposal_id": "p1", "diff_hash": "0" * 64}),
        ("/approve", {"run_id": "r", "proposal_id": "p" * 33, "diff_hash": "0" * 64}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 129}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64,
                      "file_content": "x" * 100_001}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64,
                      "description": "x" * 1001}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64,
                      "topics": ["t"] * 51}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64,
                      "topics": ["t" * 101]}),
        ("/approve", {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64,
                      "license_key": "k" * 51}),
        ("/license-preview", {"run_id": "r", "proposal_id": "p1", "license_key": "mit",
                              "copyright_holder": "x" * 1001}),
        ("/undo", {"action_id": "a" * 65}),
    ],
)
def test_an_oversized_field_is_rejected_before_any_work(client, path, body):
    assert client.post(path, json=body).status_code == 422


def test_fields_at_the_bound_are_still_read_by_the_existing_checks(client, gh):
    p = proposal("update_description")
    store_run(p)
    # 350 < length <= 1000: the endpoint's own rule answers (400), not the size bound (422)
    assert approve(client, p, description="x" * 1000).status_code == 400
    # 50,000 < length <= 100,000: the file-size rule answers (400)
    q = proposal()
    store_run(q, run_id="run2")
    assert approve(client, q, run_id="run2", file_content="x" * 100_000).status_code == 400


# ---------------------------------------------------------------- rate


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(server, "monotonic", lambda: now[0])
    return now


def undo(client):
    return client.post("/undo", json={"action_id": "nothing"})


def test_requests_over_the_limit_get_429_until_the_window_passes(client, clock, monkeypatch):
    monkeypatch.setitem(server.RATE_LIMITS, "/undo", (3, 60))

    assert [undo(client).status_code for _ in range(3)] == [404, 404, 404]
    blocked = undo(client)
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1

    clock[0] += 61
    assert undo(client).status_code == 404


def test_the_window_slides_rather_than_resetting_all_at_once(client, clock, monkeypatch):
    monkeypatch.setitem(server.RATE_LIMITS, "/undo", (2, 60))

    undo(client)           # t = 0
    clock[0] += 40
    undo(client)           # t = 40
    assert undo(client).status_code == 429
    clock[0] += 25         # t = 65: the first one has aged out, the second has not
    assert undo(client).status_code == 404
    assert undo(client).status_code == 429


def test_each_endpoint_has_its_own_allowance(client, clock, monkeypatch):
    monkeypatch.setitem(server.RATE_LIMITS, "/undo", (1, 60))
    undo(client)
    assert undo(client).status_code == 429
    assert client.post("/approve", json={"run_id": "r", "proposal_id": "p1",
                                         "diff_hash": "0" * 64}).status_code == 404


def test_refused_unauthenticated_requests_do_not_use_up_the_allowance(clock, monkeypatch):
    monkeypatch.setitem(server.RATE_LIMITS, "/undo", (2, 60))
    anonymous = TestClient(server.app)

    for _ in range(5):
        assert anonymous.post("/undo", json={"action_id": "x"}).status_code == 401

    assert undo(authed_client()).status_code == 404


def test_the_default_limits_are_generous_for_one_person_but_finite():
    analyze_limit, window = server.RATE_LIMITS["/analyze"]
    assert 5 <= analyze_limit <= 30
    assert window == 60
    assert set(server.RATE_LIMITS) == {"/analyze", "/license-preview", "/approve", "/undo"}


# ---------------------------------------------------------------- stored state


def test_only_the_most_recent_runs_are_kept(client, monkeypatch):
    monkeypatch.setattr(server, "MAX_RUNS", 3)
    ids = []
    for i in range(5):
        monkeypatch.setattr(server, "run_agent", lambda repo, i=i: analysis_result(f"run-{i}"))
        repo = f"{server.SANDBOX_ORG}/no-license"
        ids.append(client.post("/analyze", json={"repo": repo}).json()["run_id"])

    assert list(server.RUNS) == ["run-2", "run-3", "run-4"]
    assert ids == [f"run-{i}" for i in range(5)]


def test_an_evicted_run_can_no_longer_be_approved(client, gh, monkeypatch):
    monkeypatch.setattr(server, "MAX_RUNS", 1)
    p = proposal()
    store_run(p, run_id="old")
    server.remember(server.RUNS, "new", {"repo": "x/y"}, server.MAX_RUNS)

    assert approve(client, p, run_id="old").status_code == 404
    assert gh.calls == []


def test_only_the_most_recent_actions_are_kept(client, gh, monkeypatch):
    monkeypatch.setattr(server, "MAX_ACTIONS", 2)
    p = proposal()
    store_run(p)
    for i in range(3):
        assert approve(client, p, file_content=f"# Version {i}\n\nText.\n").status_code == 200

    assert len(server.ACTIONS) == 2
