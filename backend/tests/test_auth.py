"""Every endpoint refuses requests that do not carry the shared secret."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import server
from approval_support import AUTH, authed_client

ENDPOINTS = {
    "/analyze": {"repo": "psf/requests"},
    "/license-preview": {"run_id": "r", "proposal_id": "p1", "license_key": "mit",
                         "copyright_holder": "Ada"},
    "/approve": {"run_id": "r", "proposal_id": "p1", "diff_hash": "0" * 64},
    "/undo": {"action_id": "a"},
}


@pytest.fixture
def anonymous():
    return TestClient(server.app)


@pytest.fixture(autouse=True)
def nothing_may_run(monkeypatch):
    """An unauthenticated request must never reach the agent."""

    def boom(repo):
        raise AssertionError("run_agent was called")

    monkeypatch.setattr(server, "run_agent", boom)


@pytest.mark.parametrize("path", ENDPOINTS)
def test_a_request_without_the_secret_is_refused(anonymous, path):
    assert anonymous.post(path, json=ENDPOINTS[path]).status_code == 401


@pytest.mark.parametrize("path", ENDPOINTS)
@pytest.mark.parametrize("secret", ["wrong", "", " ", "test-api-token-extra", "éè"])
def test_a_wrong_secret_is_refused(anonymous, path, secret):
    # httpx only sends ASCII text headers; raw bytes let a non-ASCII value through.
    value = secret if secret.isascii() else secret.encode("utf-8")
    r = anonymous.post(path, json=ENDPOINTS[path], headers={"X-Repo-Token": value})
    assert r.status_code == 401


def test_the_refusal_comes_before_body_validation(anonymous):
    assert anonymous.post("/approve", json={}).status_code == 401


@pytest.mark.parametrize(
    "path, expected",
    [("/analyze", 400), ("/license-preview", 404), ("/approve", 404), ("/undo", 404)],
)
def test_the_right_secret_gets_through_to_the_endpoint(path, expected):
    body = dict(ENDPOINTS[path])
    if path == "/analyze":
        body["repo"] = "not a repo"
    assert authed_client().post(path, json=body).status_code == expected


def test_the_secret_header_is_allowed_by_cors():
    r = TestClient(server.app).options(
        "/approve",
        headers={
            "Origin": "chrome-extension://abcdefghijklmnop",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-repo-token",
        },
    )
    assert r.status_code == 200
    assert "x-repo-token" in r.headers["access-control-allow-headers"].lower()


def test_the_backend_refuses_to_start_without_a_secret():
    backend = Path(server.__file__).resolve().parent
    # An empty value counts as set, so a real backend/.env cannot fill it in.
    env = {**os.environ, "REPO_API_TOKEN": ""}

    done = subprocess.run(
        [sys.executable, "-c", "import server"],
        cwd=backend, env={**env, "PYTHONPATH": str(backend)},
        capture_output=True, text=True, timeout=60,
    )

    assert done.returncode != 0
    assert "REPO_API_TOKEN" in done.stderr


def test_the_helper_really_sends_the_secret():
    assert AUTH["X-Repo-Token"] == os.environ["REPO_API_TOKEN"]
