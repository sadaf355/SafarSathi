"""Measure how well each explainer sticks to the facts it is given.

    python scripts/eval_nugen.py                      # heuristic baseline (no key)
    NUGEN_API_KEY=... python scripts/eval_nugen.py    # also the aligned Nugen model

Runs the 60 benchmark contexts through each source and reports how many
explanations are grounded (services/grounding.py): they state the headline risk
and its figure, and quote no number the context does not support.

Why not "agreement with the reference answers"? Each reference begins with the
heuristic's own explanation (it is the alignment dataset's teacher) and then adds
a recovery recommendation, so agreement only measures imitation. Groundedness is
the same yardstick for any source.

Note what this does NOT measure: prose quality, or a wrong sentence that has no
figures in it. It is a floor for trustworthiness, not a quality score.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import grounding, nugen_service  # noqa: E402

BENCHMARK = Path(__file__).resolve().parent / "nugen_benchmark.json"


def contexts():
    for row in json.loads(BENCHMARK.read_text(encoding="utf-8")):
        yield row["sample_num"], json.loads(row["instruction"].split("\n\n", 1)[1])


def evaluate(name, explain):
    grounded = unsupported = missing = failed = total = 0
    examples = []
    for number, ctx in contexts():
        total += 1
        text = explain(ctx)
        if not text:
            failed += 1
            continue
        report = grounding.check_cascade(ctx, text)
        grounded += report.ok
        unsupported += bool(report.unsupported)
        missing += bool(report.missing)
        if not report.ok and len(examples) < 5:
            examples.append((number, report.reason))
    answered = total - failed
    print(f"{name:<22} grounded {grounded}/{answered}"
          f"  (invented figures in {unsupported}, headline missing in {missing}, no answer in {failed}/{total})")
    for number, reason in examples:
        print(f"    sample {number}: {reason}")


if __name__ == "__main__":
    evaluate("Heuristic", nugen_service.heuristic_explanation)

    nugen = nugen_service.client()
    if nugen.configured:
        evaluate(
            f"Nugen ({nugen.model_id})",
            lambda ctx: nugen.chat(nugen_service.SYSTEM_PROMPT, json.dumps(ctx, ensure_ascii=False), max_tokens=450),
        )
    else:
        print("Set NUGEN_API_KEY to also measure the aligned model.")
