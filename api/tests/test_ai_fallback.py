"""Gemini calls from the API: per-attempt timeout, and the fallback model when the primary is out of capacity.

Seen live (9 Dec 2026): gemini-3.8-flash congested on its own (median 67 s; gemini-3.5-flash 1.9 s in the same minute),
so text intake ran past 120 s.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.genai import errors

from thula import ai as ai_mod


class FakeModels:
    def __init__(self, fail_on=(), code=504):
        self.calls, self.fail_on, self.code = [], set(fail_on), code

    def generate_content(self, model, contents, config):
        self.calls.append((model, config.http_options.timeout))
        if model in self.fail_on:
            cls = errors.ServerError if self.code >= 500 else errors.ClientError
            raise cls(self.code, {"error": {"code": self.code, "message": "x", "status": "X"}})
        return SimpleNamespace(text='{"ok": true}')


def _ai(models, fallback="gemini-3.5-flash"):
    a = ai_mod.AI.__new__(ai_mod.AI)
    a.s = SimpleNamespace(model_flash="gemini-3.8-flash", model_fallback=fallback, ai_live=True)
    a.live, a._client = True, SimpleNamespace(models=models)
    a.usage, a.last_model = ai_mod.Counter(), None
    return a


@pytest.fixture(autouse=True)
def closed_breaker(monkeypatch):
    monkeypatch.setattr(ai_mod, "BREAKER", ai_mod.Breaker())
    monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)


def test_primary_answers_with_a_per_attempt_timeout():
    m = FakeModels()
    assert _ai(m).generate_json("extract_request", "p", {}) == {"ok": True}
    assert m.calls == [("gemini-3.8-flash", 40_000)]


def test_compilation_gets_more_time():
    m = FakeModels()
    _ai(m).generate_json("compile_rules", "p", {})
    assert m.calls == [("gemini-3.8-flash", 150_000)]


@pytest.mark.parametrize("code", [504, 429])
def test_capacity_failure_goes_to_the_fallback_and_trips_the_breaker(code):
    m = FakeModels(fail_on={"gemini-3.8-flash"}, code=code)
    a = _ai(m)
    assert a.generate_json("extract_request", "p", {}) == {"ok": True}
    assert [c[0] for c in m.calls] == ["gemini-3.8-flash", "gemini-3.5-flash"]
    a.generate_text("letter_phrasing", "p")  # breaker open: straight to the fallback, no 40 s wait on the primary
    assert [c[0] for c in m.calls][2:] == ["gemini-3.5-flash"]


def test_breaker_closes_again(monkeypatch):
    m = FakeModels(fail_on={"gemini-3.8-flash"})
    a = _ai(m)
    a.generate_text("t", "p")
    monkeypatch.setattr(ai_mod.BREAKER, "open_until", 0.0)
    m.fail_on.clear()
    a.generate_text("t", "p")
    assert m.calls[-1][0] == "gemini-3.8-flash"


def test_a_bad_request_does_not_switch_models():
    m = FakeModels(fail_on={"gemini-3.8-flash"}, code=400)
    with pytest.raises(errors.ClientError):
        _ai(m).generate_text("t", "p")
    assert [c[0] for c in m.calls] == ["gemini-3.8-flash"] and ai_mod.BREAKER.closed()


def test_an_explicit_model_never_falls_back():
    m = FakeModels(fail_on={"gemini-3.5-flash-lite"})
    with pytest.raises(errors.ServerError):
        _ai(m).generate_text("t", "p", model="gemini-3.5-flash-lite")
    assert [c[0] for c in m.calls] == ["gemini-3.5-flash-lite"]


def test_fallback_off():
    m = FakeModels(fail_on={"gemini-3.8-flash"})
    with pytest.raises(errors.ServerError):
        _ai(m, fallback="").generate_text("t", "p")
    assert len(m.calls) == 1


def test_usage_records_the_model_that_actually_answered():
    a = _ai(FakeModels(fail_on={"gemini-3.8-flash"}))
    a.generate_text("t", "p")
    a.generate_text("t", "p")
    assert a.models_used() == {"gemini-3.5-flash": 2} and a.last_model == "gemini-3.5-flash"
