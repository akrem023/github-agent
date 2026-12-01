"""Runs, actions and idempotency keys survive a restart, and old runs expire."""

import logging
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import server
import state
from approval_support import approve, authed_client, proposal, store_run

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture
def clock(monkeypatch):
    """A clock the test moves by hand."""

    class Clock:
        now = 1_000_000.0

    monkeypatch.setattr(state, "_now", lambda: Clock.now)
    return Clock


def approved_action(client, gh):
    p = proposal()
    store_run(p)
    return p, approve(client, p).json()["action_id"]


def restart():
    """A new backend process: new store objects over the same database file."""
    server.RUNS = state.Store("runs", ttl=server.RUN_TTL_SECONDS)
    server.ACTIONS = state.Store("actions")
    server.IDEMPOTENCY = state.Store("idempotency")


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    for name in ("RUNS", "ACTIONS", "IDEMPOTENCY"):
        monkeypatch.setattr(server, name, getattr(server, name))
    yield


# ---------------------------------------------------------------- the store

def test_a_store_keeps_json_values():
    store = state.Store("things")
    value = {"text": "naïve café ☕", "n": 3, "ok": True, "none": None, "list": [1, {"a": []}]}

    store["a"] = value

    assert store["a"] == value
    assert "a" in store
    assert store.get("missing") is None
    assert len(store) == 1


def test_reading_returns_a_copy_that_must_be_stored_again():
    store = state.Store("things")
    store["a"] = {"n": 1}

    copy = store["a"]
    copy["n"] = 2
    assert store["a"] == {"n": 1}

    store["a"] = copy
    assert store["a"] == {"n": 2}


def test_entries_come_back_oldest_first_and_can_be_deleted(clock):
    store = state.Store("things")
    for i, key in enumerate(["b", "a", "c"]):
        clock.now += 1
        store[key] = {"i": i}

    assert list(store) == ["b", "a", "c"]

    del store["a"]
    assert list(store) == ["b", "c"]

    with pytest.raises(KeyError):
        del store["a"]

    with pytest.raises(KeyError):
        store["a"]

    store.clear()
    assert len(store) == 0
    assert store == {}


def test_a_table_name_cannot_carry_sql():
    with pytest.raises(ValueError):
        state.Store("things; DROP TABLE runs")


def test_stores_in_different_tables_do_not_see_each_other():
    state.Store("one")["k"] = {"v": 1}
    assert "k" not in state.Store("two")


def test_a_second_store_object_sees_the_same_data():
    state.Store("things")["k"] = {"v": 1}
    assert state.Store("things")["k"] == {"v": 1}


def test_another_process_sees_the_data():
    state.Store("actions")["a1"] = {"repo": "owner/name"}

    out = subprocess.run(
        [sys.executable, "-c",
         f"import sys; sys.path.insert(0, {str(BACKEND)!r}); import state; "
         "print(state.Store('actions')['a1']['repo'])"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()

    assert out == "owner/name"


def test_writers_in_several_threads_lose_nothing():
    store = state.Store("things")

    def write(worker):
        for i in range(10):
            store[f"{worker}-{i}"] = {"worker": worker, "i": i}

    threads = [threading.Thread(target=write, args=(w,)) for w in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(store) == 80


# ---------------------------------------------------------------- expiry

def test_an_entry_expires_after_its_ttl(clock):
    store = state.Store("things", ttl=100)
    store["k"] = {"v": 1}

    clock.now += 99
    assert store["k"] == {"v": 1}

    clock.now += 2
    assert "k" not in store
    assert len(store) == 0


def test_expired_rows_are_deleted_not_just_hidden(clock, isolated_db):
    store = state.Store("things", ttl=100)
    store["k"] = {"v": 1}
    clock.now += 101

    list(store)  # any read evicts

    con = sqlite3.connect(isolated_db)
    assert con.execute("SELECT COUNT(*) FROM things").fetchone() == (0,)
    con.close()


def test_storing_an_entry_again_does_not_extend_its_life(clock):
    store = state.Store("things", ttl=100)
    store["k"] = {"v": 1}

    clock.now += 90
    store["k"] = {"v": 2}
    assert store["k"] == {"v": 2}

    clock.now += 20
    assert "k" not in store


def test_a_store_without_a_ttl_keeps_entries(clock):
    store = state.Store("things")
    store["k"] = {"v": 1}

    clock.now += 10 * 365 * 24 * 3600

    assert store["k"] == {"v": 1}


def test_an_expired_run_can_no_longer_be_approved(client, gh, clock):
    p = proposal()
    store_run(p)

    clock.now += server.RUN_TTL_SECONDS + 1

    r = approve(client, p)

    assert r.status_code == 404
    assert gh.calls == []
    assert len(server.RUNS) == 0


def test_a_run_that_is_still_fresh_can_be_approved(client, gh, clock):
    p = proposal()
    store_run(p)

    clock.now += server.RUN_TTL_SECONDS - 60

    assert approve(client, p).status_code == 200


# ---------------------------------------------------------------- restart

def test_a_pending_run_survives_a_restart(gh):
    p = proposal()
    store_run(p)

    restart()

    assert approve(authed_client(), p).status_code == 200
    assert gh.count("open_pr") == 1


def test_an_action_can_still_be_undone_after_a_restart(client, gh):
    _, action_id = approved_action(client, gh)

    restart()
    r = authed_client().post("/undo", json={"action_id": action_id})

    assert r.status_code == 200
    assert gh.names() == ["open_pr", "undo_action"]
    assert server.ACTIONS[action_id]["undone"] is True


def test_an_undo_is_remembered_after_a_restart(client, gh):
    _, action_id = approved_action(client, gh)
    client.post("/undo", json={"action_id": action_id})

    restart()
    r = authed_client().post("/undo", json={"action_id": action_id})

    assert r.json()["note"] == "This action has already been undone."
    assert gh.names().count("undo_action") == 1


def test_approving_the_same_proposal_after_a_restart_does_not_repeat_the_write(client, gh):
    p, action_id = approved_action(client, gh)

    restart()
    again = approve(authed_client(), p)

    assert again.status_code == 200
    assert again.json()["already_done"] is True
    assert again.json()["action_id"] == action_id
    assert gh.count("open_pr") == 1


def test_a_license_preview_survives_a_restart(client, gh, monkeypatch):
    template = {
        "key": "mit", "name": "MIT License", "description": "d", "permissions": [],
        "conditions": [], "limitations": [], "html_url": "https://example.test/mit",
        "content": "MIT License\n\nCopyright (c) [year] [fullname]\n",
    }
    monkeypatch.setattr(server, "fetch_license_template", lambda key: dict(template))
    p = proposal("add_license")
    store_run(p)
    text = client.post("/license-preview", json={
        "run_id": "run1", "proposal_id": "p1", "license_key": "mit",
        "copyright_holder": "Ada Lovelace", "year": 2026,
    }).json()["file_content"]

    restart()
    r = approve(authed_client(), p, license_key="mit", file_content=text)

    assert r.status_code == 200
    assert gh.last("open_pr")["file_content"] == text


# ---------------------------------------------------------------- the trail

def test_every_approval_and_undo_is_logged(client, gh, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")

    _, action_id = approved_action(client, gh)
    client.post("/undo", json={"action_id": action_id})

    lines = [r.getMessage() for r in caplog.records if r.name == "uvicorn.error"]
    approved = [l for l in lines if l.startswith("Approved open_pr")]
    undone = [l for l in lines if l.startswith("Undid open_pr")]

    assert len(approved) == 1
    assert "run1" in approved[0] and action_id in approved[0]
    assert "https://example.test/" in approved[0]
    assert len(undone) == 1 and action_id in undone[0]
