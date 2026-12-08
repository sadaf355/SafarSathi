"""Measure free-text disruption extraction on the labelled sets.

    python scripts/eval_extraction.py              # heuristic only (no key needed)
    ANTHROPIC_API_KEY=... python scripts/eval_extraction.py   # heuristic + LLM fallback

Prints type/duration accuracy for the HELDOUT set (the honest estimate), the SPENT
sets (used to fix rules) and the TUNED set (a regression guard). See
app/tests/data/extraction_cases.py for what each is. With a key it runs the
real fallback path, which the unit tests can only exercise with a fake client,
so this is how you find out what the model adds on top of the heuristic.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import assistant_service, disruption_extraction  # noqa: E402
from app.tests.data.extraction_cases import HELDOUT, SPENT, TUNED  # noqa: E402


def evaluate(name, cases, use_service):
    type_ok = delay_ok = 0
    misses = []
    for text, want_type, want_delay in cases:
        if use_service:
            out = assistant_service.extract_disruption(None, text)
            got_type, got_delay = out.type, out.delay_minutes
        else:
            r = disruption_extraction.extract(text)
            got_type, got_delay = r.type, r.delay_minutes
        t = got_type == want_type
        d = want_delay is None or got_delay == want_delay
        type_ok += t
        delay_ok += d
        if not (t and d):
            misses.append((text, want_type, got_type))
    n = len(cases)
    print(f"{name:<34} type {type_ok}/{n} ({type_ok / n:.0%})   duration {delay_ok}/{n} ({delay_ok / n:.0%})")
    for text, want, got in misses:
        print(f"    miss: {text!r}  expected {want}, got {got}")


if __name__ == "__main__":
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    print("Heuristic only")
    evaluate("  HELDOUT (honest estimate)", HELDOUT, use_service=False)
    evaluate("  SPENT (used to fix rules)", SPENT, use_service=False)
    evaluate("  TUNED (regression guard)", TUNED, use_service=False)
    if has_key:
        print("\nHeuristic + LLM fallback (real model calls)")
        evaluate("  HELDOUT (honest estimate)", HELDOUT, use_service=True)
    else:
        print("\nSet ANTHROPIC_API_KEY to also measure the LLM fallback.")
