"""Measured accuracy of free-text disruption extraction, and the rules for when
and how a language model is allowed to override the heuristic.

The numbers asserted here are floors, not targets to tune up to. See
data/extraction_cases.py for which set is which and why each is retired once a
rule has been adjusted for it.
"""

import sys
import types

import pytest

from app.services import assistant_service, disruption_extraction
from app.tests.data.extraction_cases import HELDOUT, SPENT, TUNED


def _score(cases):
    type_ok = delay_ok = confident_wrong = 0
    misses = []
    for text, want_type, want_delay in cases:
        got = disruption_extraction.extract(text)
        t = got.type == want_type
        d = want_delay is None or got.delay_minutes == want_delay
        type_ok += t
        delay_ok += d
        if not (t and d):
            misses.append((text, want_type, got.type, got.confidence))
            if got.type is not None and got.confidence > assistant_service.LLM_FALLBACK_CONFIDENCE:
                confident_wrong += 1
    return type_ok, delay_ok, confident_wrong, misses


def test_tuned_set_is_fully_correct_as_a_regression_guard():
    type_ok, delay_ok, _, misses = _score(TUNED)
    assert (type_ok, delay_ok) == (len(TUNED), len(TUNED)), misses


def test_spent_sets_do_not_regress_and_never_produce_a_confident_wrong_answer():
    """Measured after the fixes: 45/50 on type. These sets were used to fix rules, so
    this is a floor, not an accuracy figure."""
    type_ok, delay_ok, confident_wrong, misses = _score(SPENT)
    assert type_ok >= 45, misses
    assert delay_ok == len(SPENT), misses
    assert confident_wrong == 0, misses


def test_heldout_accuracy_floor():
    """The honest estimate: measured once, no rule changed for it afterwards (85%)."""
    type_ok, delay_ok, confident_wrong, misses = _score(HELDOUT)
    n = len(HELDOUT)
    assert type_ok / n >= 0.8, f"type accuracy {type_ok}/{n}: {misses}"
    assert delay_ok == n, misses
    # Exactly the one known confident error (the weather question, below). A second
    # means a rule change made things worse.
    assert confident_wrong <= 1, misses


@pytest.mark.xfail(strict=True, reason="Known: a weather QUESTION is read as a disruption at 0.65 confidence.")
def test_a_weather_question_is_not_a_disruption_report():
    assert disruption_extraction.extract("what's the weather like in Leh next week?").type is None


KNOWN_CONFIDENT_ERROR = "what's the weather like in Leh next week?"


def test_a_wrong_answer_is_always_low_confidence_except_the_one_known_case():
    """Where the rules get the type wrong they must say they are unsure, so the model
    fallback (or the traveler's confirm card) takes over instead of the guess being
    trusted. The weather question is the single documented exception."""
    for text, want_type, _ in HELDOUT + SPENT:
        got = disruption_extraction.extract(text)
        if got.type is not None and got.type != want_type and text != KNOWN_CONFIDENT_ERROR:
            assert got.confidence <= assistant_service.LLM_FALLBACK_CONFIDENCE, text


def test_nothing_is_invented_from_small_talk():
    for text, want_type, _ in TUNED + SPENT:
        if want_type is None:
            assert disruption_extraction.extract(text).type is None, text


def test_a_delay_is_never_misread_as_a_flight_number():
    """"delayed by 45 minutes" used to yield flight number "BY 45", inflating
    confidence and risking a mismatched booking."""
    got = disruption_extraction.extract("Elephant ride is delayed by 45 minutes")
    assert got.flight_number is None
    assert got.confidence <= assistant_service.LLM_FALLBACK_CONFIDENCE
    assert disruption_extraction.extract("Flight is delayed by 90 minutes").flight_number is None
    assert disruption_extraction.extract("IndiGo 6E 2173 is delayed by 90 minutes").flight_number == "6E 2173"


def test_a_flight_classification_with_no_flight_evidence_is_only_a_guess():
    for text in ("the cruise was cancelled", "the walk starts 30 minutes late"):
        got = disruption_extraction.extract(text)
        assert got.confidence <= assistant_service.LLM_FALLBACK_CONFIDENCE, text
    assert disruption_extraction.extract("my flight was cancelled").confidence > assistant_service.LLM_FALLBACK_CONFIDENCE


def test_a_driver_cancelling_is_a_transfer_failure_not_a_flight_cancellation():
    assert disruption_extraction.extract("Driver cancelled on us at the last minute").type == "transfer-failure"
    assert disruption_extraction.extract("the airline cancelled my flight").type == "flight-cancellation"


@pytest.mark.parametrize("text", ["the layover was too short and we missed the connection", "we won't make the Delhi connection", "could not make our next flight"])
def test_missed_connection_paraphrases(text):
    assert disruption_extraction.extract(text).type == "missed-connection"


def test_an_activity_delay_is_not_mistaken_for_a_flight_delay():
    got = disruption_extraction.extract("Nubra excursion is delayed by 2 hours")
    assert got.type == "activity-delay" and got.delay_minutes == 120
    assert disruption_extraction.extract("my flight to Leh is delayed by 2 hours").type == "flight-delay"


@pytest.mark.parametrize(
    "text,minutes",
    [("an hour and a half late", 90), ("half an hour delay", 30), ("delayed by two hours", 120), ("a 2.5 hour delay", 150)],
)
def test_spoken_durations(text, minutes):
    assert disruption_extraction.extract(text).delay_minutes == minutes


# --- when the language model is consulted, and what it may change ----------------


def _call(text, monkeypatch, llm):
    calls = []

    def fake(t):
        calls.append(t)
        return llm

    monkeypatch.setattr(assistant_service, "_llm_extract", fake)
    return assistant_service.extract_disruption(None, text), calls


def test_a_confident_heuristic_result_never_calls_the_model(monkeypatch):
    out, calls = _call("IndiGo 6E 2173 BOM-DEL is delayed by 95 minutes", monkeypatch, {"type": "flight-cancellation"})
    assert calls == [] and out.type == "flight-delay" and out.source == "fallback"


def test_a_weak_result_is_sent_to_the_model_and_merged(monkeypatch):
    out, calls = _call("Air India pulled the Leh flight this evening", monkeypatch, {"type": "flight-cancellation", "delayMinutes": None, "flightNumber": None})
    assert len(calls) == 1
    assert out.type == "flight-cancellation" and out.source == "llm"


def test_the_boundary_is_inclusive(monkeypatch):
    """A bare 'delayed' scores exactly 0.5; that is the weakest thing it classifies."""
    assert disruption_extraction.extract("my flight was moved").confidence == assistant_service.LLM_FALLBACK_CONFIDENCE
    _, calls = _call("my flight was moved", monkeypatch, None)
    assert len(calls) == 1


@pytest.mark.parametrize("bad", [0, -5, 99999, True, "90", 12.5])
def test_an_implausible_model_delay_is_ignored(monkeypatch, bad):
    out, _ = _call("it was pushed back", monkeypatch, {"type": "flight-delay", "delayMinutes": bad})
    assert out.delay_minutes == disruption_extraction.DEFAULT_DELAY_MINUTES  # heuristic default, not the junk


def test_a_model_failure_keeps_the_heuristic_answer(monkeypatch):
    out, _ = _call("my flight was moved", monkeypatch, None)
    assert out.type == "flight-delay" and out.source == "fallback"


# --- the real _llm_extract parsing, with a fake client (no network) --------------


def _fake_anthropic(monkeypatch, reply_text, *, raises=False):
    class _Messages:
        def create(self, **kwargs):
            if raises:
                raise RuntimeError("boom")
            return types.SimpleNamespace(content=[types.SimpleNamespace(text=reply_text)])

    fake = types.SimpleNamespace(Anthropic=lambda api_key: types.SimpleNamespace(messages=_Messages()))
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(assistant_service.get_settings(), "anthropic_api_key", "test-key", raising=False)


def test_llm_extract_parses_json_wrapped_in_prose(monkeypatch):
    _fake_anthropic(monkeypatch, 'Sure! {"type": "hotel-cancellation", "delayMinutes": null, "flightNumber": null} Hope that helps')
    assert assistant_service._llm_extract("the resort dropped our booking")["type"] == "hotel-cancellation"


def test_llm_extract_rejects_an_unknown_type(monkeypatch):
    _fake_anthropic(monkeypatch, '{"type": "alien-abduction", "delayMinutes": 30}')
    assert assistant_service._llm_extract("x")["type"] is None


def test_llm_extract_survives_garbage_and_errors(monkeypatch):
    _fake_anthropic(monkeypatch, "I cannot help with that")
    assert assistant_service._llm_extract("x") is None
    _fake_anthropic(monkeypatch, "", raises=True)
    assert assistant_service._llm_extract("x") is None


def test_llm_extract_is_skipped_without_a_key(monkeypatch):
    monkeypatch.setattr(assistant_service.get_settings(), "anthropic_api_key", None, raising=False)
    assert assistant_service._llm_extract("anything") is None
