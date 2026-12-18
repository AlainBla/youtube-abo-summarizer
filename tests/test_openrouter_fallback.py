"""Reasoning effort, fallback model and the long-video output budget.

mistralai/mistral-5-nano is a reasoning model that thinks until max_tokens
unless told otherwise, and returned no content at all on the first try. These
tests pin what keeps that from reaching the store: the effort goes into every
request of the primary model, a failure moves on to LLM_FALLBACK_MODEL, and the
caller learns which model actually answered.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest

import openrouter

GOOD = "<p>Zusammenfassung.</p>\n<!-- tags: -->"


class _Message:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content, finish_reason):
        self.message = _Message(content)
        self.finish_reason = finish_reason


class _Response:
    def __init__(self, content, finish_reason="stop"):
        self.choices = [_Choice(content, finish_reason)]


class _Completions:
    """Answers per model; records every request's keyword arguments."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers[kwargs["model"]]
        return answer() if callable(answer) else answer


class _Client:
    def __init__(self, completions):
        self.chat = type("Chat", (), {"completions": completions})()


@pytest.fixture(autouse=True)
def quiet_tags(monkeypatch):
    monkeypatch.setattr(openrouter.tag_vocab, "record_candidates", lambda r: None)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_MODEL", raising=False)
    return monkeypatch


def _install(monkeypatch, answers):
    completions = _Completions(answers)
    monkeypatch.setattr(openrouter, "build_client", lambda: _Client(completions))
    return completions


def _run(transcript="[0:00] Transkript"):
    return openrouter.summarize_with_fallback("vid1", "Titel", transcript, "primary")


def test_no_effort_sends_no_reasoning_parameter(env):
    calls = _install(env, {"primary": _Response(GOOD)}).calls
    _run()
    assert "extra_body" not in calls[0]


def test_effort_goes_to_the_primary_model(env):
    env.setenv("LLM_REASONING_EFFORT", "low")
    calls = _install(env, {"primary": _Response(GOOD)}).calls
    assert _run()[2] == "primary"
    assert calls[0]["extra_body"] == {"reasoning": {"effort": "low"}}


def test_empty_answer_falls_back_and_reports_the_fallback_model(env):
    env.setenv("LLM_REASONING_EFFORT", "low")
    env.setenv("LLM_FALLBACK_MODEL", "fallback")
    calls = _install(env, {
        "primary": _Response(None, "length"),
        "fallback": _Response(GOOD),
    }).calls
    html, _tags, used = _run()
    assert used == "fallback"
    assert "Zusammenfassung" in html
    # The fallback is asked as it worked before: without a reasoning parameter.
    assert "extra_body" not in calls[-1]


def test_rejected_summary_and_api_error_fall_back_too(env):
    class _ProviderDown(openrouter.APIError):
        def __init__(self):  # APIError wants an HTTP request object; not needed here
            Exception.__init__(self, "provider down")

    env.setenv("LLM_FALLBACK_MODEL", "fallback")
    _install(env, {"primary": _Response("<p>abgebrochen mitten im", "stop"),
                   "fallback": _Response(GOOD)})
    assert _run()[2] == "fallback"

    def boom():
        raise _ProviderDown()
    _install(env, {"primary": boom, "fallback": _Response(GOOD)})
    assert _run()[2] == "fallback"


def test_without_fallback_the_error_propagates_unchanged(env):
    _install(env, {"primary": _Response(None, "length")})
    with pytest.raises(ValueError, match="no content"):
        _run()


def test_failing_fallback_raises_its_own_error(env):
    env.setenv("LLM_FALLBACK_MODEL", "fallback")
    _install(env, {"primary": _Response(None, "length"),
                   "fallback": _Response("<p>abgebrochen mitten im", "stop")})
    with pytest.raises(openrouter.SummaryRejected):
        _run()


def test_fallback_equal_to_primary_is_not_asked_twice(env):
    env.setenv("LLM_FALLBACK_MODEL", "primary")
    calls = _install(env, {"primary": _Response(None, "length")}).calls
    with pytest.raises(ValueError):
        _run()
    assert len(calls) == 1


def test_long_videos_get_twice_the_output_budget(env):
    calls = _install(env, {"primary": _Response(GOOD)}).calls
    _run("[0:00] a\n[1:59:59] b")
    _run("[0:00] a\n[2:00:00] b")
    assert calls[0]["max_tokens"] == openrouter._MAX_OUTPUT
    assert calls[1]["max_tokens"] == 2 * openrouter._MAX_OUTPUT


def test_chunk_pass_gets_room_for_reasoning(env, monkeypatch):
    env.setenv("LLM_REASONING_EFFORT", "low")
    monkeypatch.setattr(openrouter, "_CHUNK_MAX_CHARS", 20)
    calls = _install(env, {"primary": _Response(GOOD)}).calls
    _run("[0:00] erster Abschnitt\n[0:30] zweiter Abschnitt\n")
    chunk_calls = [c for c in calls if c["max_tokens"] != openrouter._MAX_OUTPUT]
    assert chunk_calls
    for c in chunk_calls:
        assert c["max_tokens"] == openrouter._CHUNK_OUTPUT + openrouter._REASONING_RESERVE
        assert c["extra_body"] == {"reasoning": {"effort": "low"}}
