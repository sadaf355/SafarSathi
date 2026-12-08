"""The daily ceiling on language-model calls (core/llm_budget.py): counting, the
two limits, day rollover, and what each AI path does when the budget is spent."""

import sys
import threading
import types
from datetime import datetime, timedelta

import httpx

from app.config import get_settings
from app.core.llm_budget import LlmBudget, budget
from app.core.nugen_client import NugenClient
from app.services import assistant_service

TRIP = "trip-ladakh-2025"


def limits(daily=500, per_traveler=100):
    s = get_settings()
    s.ai_daily_call_limit, s.ai_daily_calls_per_traveler = daily, per_traveler


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 7, 10, 0)

    def __call__(self):
        return self.now


# --- the budget -------------------------------------------------------------------


def test_the_global_limit_stops_calls_and_counts_what_it_blocked():
    limits(daily=3, per_traveler=0)
    b = LlmBudget(Clock())
    assert [b.acquire() for _ in range(5)] == [True, True, True, False, False]
    snap = b.snapshot()
    assert (snap["usedToday"], snap["remainingToday"], snap["blockedToday"], snap["dailyLimit"]) == (3, 0, 2, 3)


def test_one_traveler_cannot_spend_everyone_elses_share():
    limits(daily=100, per_traveler=2)
    b = LlmBudget(Clock())
    assert [b.acquire("alice") for _ in range(3)] == [True, True, False]
    assert b.acquire("bob") is True
    assert b.snapshot("alice")["yourUsedToday"] == 2 and b.snapshot("bob")["yourUsedToday"] == 1


def test_calls_with_no_traveler_only_count_against_the_global_limit():
    limits(daily=100, per_traveler=1)
    b = LlmBudget(Clock())
    assert all(b.acquire() for _ in range(5))


def test_check_never_spends_anything():
    limits(daily=1, per_traveler=0)
    b = LlmBudget(Clock())
    assert b.check() is None and b.check() is None
    assert b.acquire() is True
    assert b.check() == "daily"
    assert b.snapshot()["usedToday"] == 1


def test_which_limit_was_hit_is_reported():
    limits(daily=100, per_traveler=1)
    b = LlmBudget(Clock())
    b.acquire("alice")
    assert b.check("alice") == "traveler" and b.check("bob") is None


def test_a_new_day_starts_fresh():
    limits(daily=1, per_traveler=1)
    clock = Clock()
    b = LlmBudget(clock)
    assert b.acquire("alice") is True and b.acquire("alice") is False
    clock.now += timedelta(days=1)
    assert b.acquire("alice") is True
    assert b.snapshot()["blockedToday"] == 0


def test_zero_means_unlimited():
    limits(daily=0, per_traveler=0)
    b = LlmBudget(Clock())
    assert all(b.acquire("alice") for _ in range(1000))
    assert b.snapshot()["dailyLimit"] is None and b.snapshot()["remainingToday"] is None


def test_concurrent_callers_cannot_overspend():
    limits(daily=50, per_traveler=0)
    b = LlmBudget(Clock())
    granted = []

    def worker():
        granted.extend(b.acquire() for _ in range(20))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(granted) == 50 and len(granted) == 200


# --- the paths that call a model -----------------------------------------------------


def _fake_anthropic(monkeypatch, text="A helpful answer.", sink=None):
    calls = sink if sink is not None else []

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text=text)])

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=lambda api_key: types.SimpleNamespace(messages=_Messages())))
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "k", raising=False)
    return calls


def _ask(client, message="Which option is cheapest?"):
    return client.post("/api/assistant", json={"tripId": TRIP, "message": message}).json()


def test_within_budget_the_assistant_uses_the_model(client, monkeypatch):
    calls = _fake_anthropic(monkeypatch)
    body = _ask(client)
    assert body["source"] == "llm" and body["notice"] is None and len(calls) == 1


def test_when_the_budget_is_spent_the_model_is_not_called_and_the_user_is_told(client, monkeypatch):
    limits(daily=1, per_traveler=0)
    calls = _fake_anthropic(monkeypatch)
    assert _ask(client)["source"] == "llm"
    body = _ask(client)
    assert len(calls) == 1, "no second model call once the budget is spent"
    assert body["source"] == "deterministic" and body["content"]
    assert "Today's AI limit has been reached" in body["notice"]


def test_a_per_traveler_limit_says_so_differently(client, monkeypatch):
    limits(daily=100, per_traveler=1)
    calls = _fake_anthropic(monkeypatch)
    _ask(client)
    body = _ask(client)
    assert len(calls) == 1
    assert "your account" in body["notice"]


def test_no_notice_when_there_is_simply_no_key(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", None, raising=False)
    limits(daily=1, per_traveler=0)
    body = _ask(client)
    assert body["source"] == "deterministic" and body["notice"] is None


def test_a_tool_loop_stops_part_way_when_the_budget_runs_out(client, monkeypatch):
    """Each round trip spends budget; a loop cannot run past the ceiling."""
    limits(daily=1, per_traveler=0)
    rounds = []

    class _Messages:
        def create(self, **kwargs):
            rounds.append(1)
            block = types.SimpleNamespace(type="tool_use", id="t1", name="get_impact", input={})
            return types.SimpleNamespace(stop_reason="tool_use", content=[block])

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=lambda api_key: types.SimpleNamespace(messages=_Messages())))
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "k", raising=False)
    body = _ask(client)
    assert len(rounds) == 1
    assert body["source"] == "deterministic"


def test_extraction_falls_back_to_the_heuristic_when_the_budget_is_spent(monkeypatch):
    limits(daily=1, per_traveler=0)
    calls = _fake_anthropic(monkeypatch, text='{"type": "flight-cancellation"}')
    assert budget().acquire() is True  # someone else spent it
    assert assistant_service._llm_extract("Air India pulled the Leh flight") is None
    assert calls == []


def test_the_nugen_client_refuses_when_the_budget_is_spent():
    limits(daily=1, per_traveler=0)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    c = NugenClient(api_key="k", base_url="https://example.test", model_id="m", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.chat("s", "u") == "hi"
    assert c.chat("s", "u") is None
    assert c.last_error == "daily AI call limit reached" and len(calls) == 1


# --- status endpoint ------------------------------------------------------------------


def test_the_status_endpoint_reports_state_without_leaking_keys(client, monkeypatch):
    limits(daily=10, per_traveler=5)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "super-secret-key", raising=False)
    body = client.get("/api/ai/status").json()
    assert body["assistantConfigured"] is True
    assert body["budget"]["dailyLimit"] == 10 and body["budget"]["usedToday"] == 0
    assert body["usingBuiltInReasoning"] is False and body["reason"] is None
    assert "super-secret-key" not in str(body)

    limits(daily=1, per_traveler=0)
    budget().acquire()
    exhausted = client.get("/api/ai/status").json()
    assert exhausted["usingBuiltInReasoning"] is True and exhausted["reason"] == "daily_limit"


def test_with_no_ai_configured_the_status_says_built_in_reasoning(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", None, raising=False)
    body = client.get("/api/ai/status").json()
    assert body["assistantConfigured"] is False and body["usingBuiltInReasoning"] is True
