"""Record real airport delay observations over time, to validate the severity
constants in providers/airport_delay_provider.py against actual conditions.

    AVIATIONSTACK_API_KEY=... python scripts/log_airport_signals.py DEL BOM IXL --out signals.jsonl
    # run it from cron every 30 minutes for a week, then look at the file

One JSON line per airport per run: the raw average delay, the delayed share, the
sample size and the severity the risk engine would derive from them. With no key
it says so and writes nothing; it never invents an observation. Mind the
Aviationstack quota (the free tier is about 100 calls a month): one call per
airport per run.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.providers import live as live_providers  # noqa: E402
from app.providers.airport_delay_provider import AirportDelayProvider, AirportDelaySignal  # noqa: E402


def build_record(signal: AirportDelaySignal, logged_at: datetime | None = None) -> dict:
    return {
        "loggedAt": (logged_at or datetime.now(timezone.utc)).isoformat(),
        "airport": signal.airport,
        "sampleSize": signal.sample_size,
        "averageDelayMinutes": signal.average_delay_minutes,
        "delayedShare": signal.delayed_share,
        "severityPercent": signal.severity_percent,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("airports", nargs="+", help="IATA codes, e.g. DEL BOM")
    parser.add_argument("--out", default="airport_signals.jsonl")
    args = parser.parse_args(argv)

    flights = live_providers.registry().flights
    if not getattr(flights, "configured", False):
        print("AVIATIONSTACK_API_KEY is not set: nothing to record.")
        return 1
    provider = AirportDelayProvider(flights, ttl_seconds=0)
    written = 0
    with open(args.out, "a", encoding="utf-8") as handle:
        for code in args.airports:
            signal = provider.get_signal(code)
            if signal is None:
                print(f"{code}: no usable observation (too few departures, or the provider failed)")
                continue
            handle.write(json.dumps(build_record(signal)) + "\n")
            written += 1
            print(f"{code}: avg {signal.average_delay_minutes} min late, severity {signal.severity_percent}")
    print(f"{written} observation(s) appended to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
