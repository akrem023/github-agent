"""Clients get short, stable errors; the details go to the server log."""

import logging

import pytest

import agent
import server
import tools
from approval_support import approve, proposal, store_run

LEAK = "SECRET-INTERNAL-DETAIL GITHUB_CONTRIBUTION_TOKEN"
FORBIDDEN = ["SECRET-INTERNAL-DETAIL", "GITHUB_CONTRIBUTION_TOKEN", "RuntimeError",
             "ValueError", "urlopen", "Errno"]


@pytest.fixture
def server_log(caplog):
    caplog.set_level(logging.ERROR, logger="uvicorn.error")
    return caplog


def generic(response, status):
    assert response.status_code == status
    detail = response.json()["detail"]
    assert isinstance(detail, str) and detail
    for text in FORBIDDEN:
        assert text not in detail
    return detail


def test_a_failed_analysis_is_generic_and_logged(client, monkeypatch, server_log):
    def boom(repo):
        raise RuntimeError(LEAK)

    monkeypatch.setattr(server, "run_agent", boom)

    generic(client.post("/analyze", json={"repo": "psf/requests"}), 502)

    assert "SECRET-INTERNAL-DETAIL" in server_log.text
    assert "RuntimeError" in server_log.text
    assert "psf/requests" in server_log.text


def test_an_unreadable_repository_keeps_its_useful_message(client, monkeypatch, server_log):
    def missing(repo):
        raise agent.RepositoryUnreadable("Could not read the repository (not found or private?).")

    monkeypatch.setattr(server, "run_agent", missing)

    r = client.post("/analyze", json={"repo": "nobody/nothing"})

    assert r.status_code == 404
    assert "not found or private" in r.json()["detail"]


def test_a_failed_write_is_generic_and_logged(client, gh, server_log):
    p = proposal()
    store_run(p)
    gh.fail_with = RuntimeError(LEAK)

    generic(approve(client, p), 502)

    assert "SECRET-INTERNAL-DETAIL" in server_log.text
    assert "run1" in server_log.text  # the run id is in the log line


def test_an_unverifiable_account_is_generic_and_logged(client, gh, monkeypatch, server_log):
    p = proposal()
    store_run(p, repo="someone/their-project")

    def no_token(repo):
        raise RuntimeError(LEAK)

    monkeypatch.setattr(tools, "is_owned_repo", no_token)

    generic(approve(client, p), 503)

    assert "SECRET-INTERNAL-DETAIL" in server_log.text


def test_a_failed_undo_is_generic_and_logged(client, gh, server_log):
    p = proposal()
    store_run(p)
    action_id = approve(client, p).json()["action_id"]
    gh.undo_fail_with = RuntimeError(LEAK)

    generic(client.post("/undo", json={"action_id": action_id}), 502)

    assert "SECRET-INTERNAL-DETAIL" in server_log.text
    assert action_id in server_log.text


def test_a_failed_license_download_is_generic_and_logged(client, monkeypatch, server_log):
    store_run(proposal("add_license"))

    def offline(key):
        raise ValueError("Could not retrieve the official license template: "
                         "<urlopen error [Errno 11001] getaddrinfo failed>")

    monkeypatch.setattr(server, "fetch_license_template", offline)

    r = client.post("/license-preview", json={
        "run_id": "run1", "proposal_id": "p1", "license_key": "mit",
        "copyright_holder": "Ada"})

    generic(r, 502)
    assert "getaddrinfo" in server_log.text


def test_validation_messages_that_help_the_user_are_kept(client, gh):
    p = proposal(file_path=".github/workflows/ci.yml")
    store_run(p)
    r = approve(client, p)
    assert r.status_code == 400
    assert r.json()["detail"] == "This file path is not allowed."
