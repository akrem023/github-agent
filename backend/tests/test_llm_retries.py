"""One retry policy for the LLM client, tested with a scripted fake client."""

import httpx
import openai
import pytest

import agent
from fake_llm import FakeLLM, reply

REQUEST = httpx.Request("POST", "https://llm.example/v1/chat/completions")


def response(status):
    return httpx.Response(status, request=REQUEST)


def status_error(cls, status):
    return cls(f"HTTP {status}", response=response(status), body=None)


ERRORS = {
    "rate limit": lambda: status_error(openai.RateLimitError, 429),
    "connection": lambda: openai.APIConnectionError(request=REQUEST),
    "timeout": lambda: openai.APITimeoutError(request=REQUEST),
    "server error": lambda: status_error(openai.InternalServerError, 503),
}


@pytest.fixture
def slept(agent_db, monkeypatch):
    pauses = []
    monkeypatch.setattr(agent.time, "sleep", pauses.append)
    return pauses


def llm_call(monkeypatch, script):
    fake = FakeLLM(script)
    monkeypatch.setattr(agent, "client", fake)
    run = agent.Run("psf/requests")
    return run, fake


def test_the_client_has_a_short_timeout_and_no_hidden_retries():
    timeout = agent.client.timeout
    seconds = timeout if isinstance(timeout, (int, float)) else timeout.read
    assert seconds == 30
    assert agent.client.max_retries == 0


@pytest.mark.parametrize("kind", ERRORS)
def test_a_transient_error_is_retried_and_then_given_up(slept, monkeypatch, kind):
    run, fake = llm_call(monkeypatch, [ERRORS[kind](), ERRORS[kind](), ERRORS[kind]()])

    with pytest.raises(RuntimeError, match="after retries"):
        run.llm([{"role": "user", "content": "hi"}])

    assert len(fake.calls) == 3
    assert run.calls == 3  # every attempt is counted against the budget
    assert slept == [5, 10]  # no pause after the last attempt


@pytest.mark.parametrize("kind", ERRORS)
def test_a_transient_error_followed_by_success_returns_the_answer(slept, monkeypatch, kind):
    run, fake = llm_call(monkeypatch, [ERRORS[kind](), reply("ok")])

    message = run.llm([{"role": "user", "content": "hi"}])

    assert message.content == "ok"
    assert len(fake.calls) == 2
    assert slept == [5]


def test_a_rejected_request_is_retried_only_once(slept, monkeypatch):
    bad = lambda: status_error(openai.BadRequestError, 400)  # noqa: E731
    run, fake = llm_call(monkeypatch, [bad(), bad(), reply("never reached")])

    with pytest.raises(RuntimeError, match="after retries"):
        run.llm([{"role": "user", "content": "hi"}])

    assert len(fake.calls) == 2
    assert slept == []  # the same request is not worth waiting for


def test_a_rejected_request_can_succeed_on_its_single_retry(slept, monkeypatch):
    run, fake = llm_call(
        monkeypatch, [status_error(openai.BadRequestError, 400), reply("ok")]
    )
    assert run.llm([{"role": "user", "content": "hi"}]).content == "ok"
    assert len(fake.calls) == 2


def test_other_errors_are_not_retried(slept, monkeypatch):
    run, fake = llm_call(monkeypatch, [status_error(openai.AuthenticationError, 401)])

    with pytest.raises(openai.AuthenticationError):
        run.llm([{"role": "user", "content": "hi"}])

    assert len(fake.calls) == 1
    assert slept == []
