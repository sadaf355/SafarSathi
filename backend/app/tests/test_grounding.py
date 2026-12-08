"""Groundedness of AI explanations (services/grounding.py) and the live guard
that throws away a model answer quoting figures it was never given."""

import json
import re
from pathlib import Path

import pytest

from app.services import assistant_service, grounding, nugen_service

BENCHMARK = Path(__file__).resolve().parents[2] / "scripts" / "nugen_benchmark.json"

CTX = {
    "scenario": {"name": "Severe Monsoon", "duration_h": 4, "visibility_m": 300},
    "health_score": 27,
    "exposure_inr": 36400,
    "impacted": [
        {"id": "a", "title": "Mumbai → Delhi", "status": "delayed", "risk": None},
        {
            "id": "b", "title": "Delhi → Leh", "status": "broken", "available_buffer_min": 0, "required_buffer_min": 60,
            "risk": {"label": "Connection miss risk", "p": 0.964, "range": [0.83, 0.99]},
        },
    ],
}
GOOD = "Delhi → Leh breaks: 0 of the 60 minutes it needs remain. Highest risk 96% (range 83–99%), ₹36,400 exposed over 4 hours."


# --- the checker -----------------------------------------------------------------


def test_a_grounded_explanation_passes():
    report = grounding.check_cascade(CTX, GOOD)
    assert report.ok, report.reason
    assert report.required == ["Delhi → Leh", "96%"]


@pytest.mark.parametrize(
    "text,bad",
    [
        ("Delhi → Leh is at 87% risk.", "87%"),
        ("Delhi → Leh 96%, range 83–95%.", "95%"),
        ("Delhi → Leh 96%. You will wait 400 minutes.", "400 minutes"),
        ("Delhi → Leh 96%. Expect a 9 hours delay.", "9 hours"),
        ("Delhi → Leh 96%. You lose ₹80,000.", "₹80,000"),
    ],
)
def test_an_invented_figure_is_flagged(text, bad):
    report = grounding.check_cascade(CTX, text)
    assert bad in report.unsupported and not report.ok


def test_rounding_a_rupee_amount_slightly_is_tolerated_but_a_different_one_is_not():
    assert grounding.unsupported_figures(CTX, "about ₹36,400") == []
    assert grounding.unsupported_figures(CTX, "about ₹36,500") == []  # within 1%
    assert grounding.unsupported_figures(CTX, "about ₹40,000") == ["₹40,000"]


def test_hours_may_be_stated_directly_or_derived_from_minutes():
    ctx = {"delay_min": 180}
    assert grounding.unsupported_figures(ctx, "a 3 hours delay") == []
    assert grounding.unsupported_figures(ctx, "a 5 hours delay") == ["5 hours"]


def test_the_headline_risk_must_be_stated():
    report = grounding.check_cascade(CTX, "Some legs may be late; consider leaving earlier.")
    assert report.missing == ["Delhi → Leh", "96%"] and not report.ok
    assert "missing" in report.reason


def test_without_risk_figures_naming_an_affected_leg_is_enough():
    ctx = {"impacted": [{"title": "Delhi → Leh", "status": "at-risk", "risk": None}]}
    assert grounding.check_cascade(ctx, "Delhi → Leh may run late.").ok
    assert not grounding.check_cascade(ctx, "Everything is fine.").ok


def test_no_impact_means_nothing_is_required():
    assert grounding.check_cascade({"impacted": []}, "None of your bookings are exposed.").ok


# --- against the real benchmark ----------------------------------------------------


def _benchmark():
    rows = json.loads(BENCHMARK.read_text(encoding="utf-8"))
    out = []
    for row in rows:
        ctx = json.loads(row["instruction"].split("\n\n", 1)[1])
        out.append((row["sample_num"], ctx, row["response"]))
    return out


def test_the_heuristic_is_grounded_on_every_benchmark_context():
    """Also shows each reference answer BEGINS with the heuristic's explanation
    (it is the dataset's teacher), which is why agreement with the references
    cannot measure a model's quality."""
    for number, ctx, reference in _benchmark():
        text = nugen_service.heuristic_explanation(ctx)
        assert reference.startswith(text), f"sample {number}: reference no longer starts with the heuristic"
        report = grounding.check_cascade(ctx, text)
        assert report.ok, f"sample {number}: {report.reason}"


def test_tampering_with_the_headline_figure_is_caught_on_every_benchmark_item():
    caught = checked = 0
    for number, ctx, reference in _benchmark():
        match = re.search(r"at (\d+)% \(range", reference)
        if not match:
            continue  # no-impact samples have no headline figure
        checked += 1
        wrong = str((int(match.group(1)) + 7) % 100)
        report = grounding.check_cascade(ctx, reference.replace(f"at {match.group(1)}%", f"at {wrong}%"))
        caught += not report.ok
    assert checked >= 20
    assert caught == checked


# --- the live guard ---------------------------------------------------------------


class _Client:
    configured = True
    model_id = "m"
    last_error = None

    def __init__(self, reply):
        self.reply = reply

    def chat(self, *args, **kwargs):
        return self.reply


def test_a_recovery_narrative_with_invented_prices_is_rejected(monkeypatch):
    grounded = {"options_ranked": [{"name": "Go First", "cost_delta": 4200}], "deterministic_explanation": "x"}
    monkeypatch.setattr(nugen_service, "client", lambda: _Client("Go First is best and costs only ₹900."))
    assert nugen_service.explain_recovery_ranking(grounded) is None
    monkeypatch.setattr(nugen_service, "client", lambda: _Client("Go First is best at ₹4,200 extra."))
    assert nugen_service.explain_recovery_ranking(grounded) == "Go First is best at ₹4,200 extra."


def test_mitigation_tips_with_invented_minutes_fall_back_to_the_heuristic():
    assert nugen_service.grounding is grounding  # the guard is wired into this module
    impacted = [{"title": "Delhi → Leh", "status": "broken", "available_buffer_min": 0, "required_buffer_min": 60, "risk": None}]
    ok = grounding.check_figures_only({"impacted": impacted}, "Add a 60 minute buffer before Delhi → Leh")
    bad = grounding.check_figures_only({"impacted": impacted}, "Add a 240 minutes buffer before Delhi → Leh")
    assert ok.ok and not bad.ok


def test_the_claude_recovery_narrative_is_guarded_too(monkeypatch):
    import sys
    import types

    def fake_anthropic(text):
        class _Messages:
            def create(self, **kwargs):
                return types.SimpleNamespace(content=[types.SimpleNamespace(text=text)])

        return types.SimpleNamespace(Anthropic=lambda api_key: types.SimpleNamespace(messages=_Messages()))

    option = types.SimpleNamespace(
        key="o1", name="Rebook flight", tag="BEST", description="d", cost_delta=4200, time_impact_minutes=120,
        refund_recovered=0, bookings_preserved=7, total_bookings=7, feasible=True, score=80,
        residual_risk="low", provider_reason=None, id="o1", applied=False, changes=[], score_breakdown=None,
    )
    monkeypatch.setattr(nugen_service, "client", lambda: _Client(None))  # Nugen off: Claude is next
    monkeypatch.setattr(assistant_service.get_settings(), "anthropic_api_key", "k", raising=False)

    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic("It costs only ₹11 extra."))
    text, source = assistant_service.generate_recovery_narrative(None, None, [option], None)
    assert source == "deterministic" and "₹11" not in text
