"""Is an AI explanation grounded in the facts it was given?

Safar Sathi hands a language model a JSON context (the itinerary, the weather
scenario, the Digital Twin's simulated impacts, or a ranked set of recovery
options) and tells it to use only those facts. This module checks that it did,
without needing the model: every checkable figure in the text (a percentage, a
number of minutes or hours, a rupee amount) must be derivable from the context,
and the explanation must actually state the headline fact (the highest risk and
its figure).

It exists for two reasons. As a live guard, a model answer that quotes a number
it was never given is rejected and the deterministic explanation is used
instead. As a measure, the same check scores any source (the heuristic, Nugen,
Claude) on the same footing, which "agreement with the reference
answers" cannot: each reference begins with the heuristic's own explanation (the
heuristic is the dataset's teacher), so agreement only measures imitation.

Pure: no database, no network. Deliberately narrow: it checks numbers and the
headline fact, not prose quality, and it will not catch a wrong sentence that
contains no figures.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PERCENT_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*[–\-]\s*(\d+(?:\.\d+)?)\s*%")
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_MINUTES = re.compile(r"(\d+(?:\.\d+)?)\s*(?:min|mins|minutes)\b", re.I)
_HOURS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hours?)\b", re.I)
_RUPEES = re.compile(r"(?:₹|rs\.?\s*)\s*(\d[\d,]*(?:\.\d+)?)", re.I)

RUPEE_TOLERANCE = 0.01  # a model may round "₹36,400" to "₹36,000"; anything further is a different number


@dataclass
class GroundingReport:
    required: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)  # e.g. ["87%", "400 minutes"]

    @property
    def ok(self) -> bool:
        return not self.missing and not self.unsupported

    @property
    def reason(self) -> str:
        parts = []
        if self.unsupported:
            parts.append("figures not in the context: " + ", ".join(self.unsupported))
        if self.missing:
            parts.append("missing: " + ", ".join(self.missing))
        return "; ".join(parts)


def _allowed_numbers(context: object) -> set[float]:
    """Every number in the context, plus the percentage form of any 0-1 fraction."""
    allowed: set[float] = set()
    for token in _NUMBER.findall(json.dumps(context, ensure_ascii=False, default=str)):
        value = float(token)
        allowed.add(value)
        if 0 < value <= 1:
            allowed.add(round(value * 100, 6))
    # JSON fractions such as 0.964 are shown to travellers as whole percentages.
    allowed |= {float(round(v)) for v in list(allowed)}
    return allowed


def _has(allowed: set[float], value: float) -> bool:
    return any(abs(value - a) < 0.5 for a in allowed)


def unsupported_figures(context: object, text: str) -> list[str]:
    """Checkable figures in `text` that cannot be derived from `context`."""
    allowed = _allowed_numbers(context)
    bad: list[str] = []

    def check(raw: str, ok: bool, shown: str) -> None:
        if not ok and shown not in bad:
            bad.append(shown)

    for low, high in _PERCENT_RANGE.findall(text):
        for part in (low, high):
            check(part, _has(allowed, float(part)), f"{part}%")
    for match in _PERCENT.finditer(text):
        check(match.group(1), _has(allowed, float(match.group(1))), f"{match.group(1)}%")
    for match in _MINUTES.finditer(text):
        check(match.group(1), _has(allowed, float(match.group(1))), f"{match.group(1)} minutes")
    for match in _HOURS.finditer(text):
        hours = float(match.group(1))
        # Hours are fine if the context says so directly or gives the minutes.
        check(match.group(1), _has(allowed, hours) or _has(allowed, hours * 60), f"{match.group(1)} hours")
    for match in _RUPEES.finditer(text):
        amount = float(match.group(1).replace(",", ""))
        near = any(abs(amount - a) <= max(a * RUPEE_TOLERANCE, 0.5) for a in allowed)
        check(match.group(1), near, f"₹{match.group(1)}")
    return bad


def check_cascade(context: dict, text: str) -> GroundingReport:
    """Grounding check for a weather-cascade explanation."""
    report = GroundingReport(unsupported=unsupported_figures(context, text))
    impacted = context.get("impacted") or []
    risky = [i for i in impacted if i.get("risk")]
    lowered = text.lower()
    if risky:
        top = max(risky, key=lambda i: i["risk"]["p"])
        percent = round(top["risk"]["p"] * 100)
        report.required = [top["title"], f"{percent}%"]
        if top["title"].lower() not in lowered:
            report.missing.append(top["title"])
        if not re.search(rf"\b{percent}\s*%", text):
            report.missing.append(f"{percent}%")
    elif impacted:
        report.required = ["at least one affected leg"]
        if not any(i["title"].lower() in lowered for i in impacted):
            report.missing.append("at least one affected leg")
    return report


def check_figures_only(context: object, text: str) -> GroundingReport:
    """For narratives (recovery ranking, mitigation tips) where only invented
    figures can be checked reliably."""
    return GroundingReport(unsupported=unsupported_figures(context, text))
