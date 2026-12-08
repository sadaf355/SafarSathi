"""Live airport delay signal, derived from real departures.

For an airport (IATA code) this looks at the departures Aviationstack currently
lists, measures how late they actually are, and reduces that to one number the
risk engine can use. It is a real observation or nothing:

* no API key, a provider error, or fewer than `min_samples` departures with a
  usable delay all give `None` - never a guessed or simulated value;
* the result is cached per airport (TTL) so repeated risk calculations, and the
  background prediction job, do not burn the provider's quota;
* it never raises.

Pure mapping (`severity_percent`) is deterministic, like the weather one, so the
same observation always scores the same.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from statistics import mean
from typing import Protocol

from app.core.datetime_utils import utcnow_naive

logger = logging.getLogger("safarsathi.airport_signal")

DELAYED_THRESHOLD_MINUTES = 15  # the usual definition of a "delayed" departure


@dataclass(frozen=True)
class AirportDelaySignal:
    airport: str
    sample_size: int
    average_delay_minutes: float  # across sampled departures (on-time ones count as 0)
    delayed_share: float  # 0..1 of sampled departures >= 15 min late
    observed_at: datetime
    source: str = "live"

    @property
    def severity_percent(self) -> int:
        """0-100. Mostly how late departures are on average (a 75-minute average
        saturates it), plus how widespread the lateness is."""
        average_part = min(self.average_delay_minutes / 75.0, 1.0) * 70
        share_part = max(0.0, min(self.delayed_share, 1.0)) * 30
        return int(round(min(100.0, average_part + share_part)))

    @property
    def description(self) -> str:
        return (
            f"Live: {self.airport} departures averaging {self.average_delay_minutes:.0f} min late "
            f"({self.delayed_share:.0%} of {self.sample_size} flights delayed 15+ min)"
        )


class _FlightSource(Protocol):
    configured: bool

    def search(self, flight_number=None, dep_iata=None, arr_iata=None, limit: int = 20): ...


def _departure_delay_minutes(flight) -> float | None:
    """Minutes late of one departure: actual (or estimated) vs scheduled departure
    when both are known, else the provider's own delay figure."""
    scheduled = getattr(flight, "scheduled_departure", None)
    observed = getattr(flight, "actual_departure", None) or getattr(flight, "estimated_departure", None)
    if scheduled is not None and observed is not None:
        try:
            return max(0.0, (observed - scheduled).total_seconds() / 60.0)
        except TypeError:  # naive vs aware datetimes: do not guess
            pass
    delay = getattr(flight, "delay_minutes", None)
    if isinstance(delay, (int, float)) and not isinstance(delay, bool):
        return max(0.0, float(delay))
    return None


class AirportDelayProvider:
    def __init__(self, flights: _FlightSource, *, ttl_seconds: int = 900, min_samples: int = 5, sample_size: int = 20):
        self._flights = flights
        self._ttl = max(0, ttl_seconds)
        self._min_samples = max(1, min_samples)
        self._sample_size = max(1, sample_size)
        self._cache: dict[str, tuple[AirportDelaySignal | None, datetime]] = {}
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(getattr(self._flights, "configured", False))

    def get_signal(self, airport: str) -> AirportDelaySignal | None:
        code = (airport or "").strip().upper()
        if not code or not self.configured:
            return None
        now = utcnow_naive()
        with self._lock:
            cached = self._cache.get(code)
        if cached and (now - cached[1]).total_seconds() < self._ttl:
            return cached[0]  # a cached "no data" is cached too: do not retry every call

        signal = self._fetch(code, now)
        with self._lock:
            self._cache[code] = (signal, now)
        return signal

    def _fetch(self, code: str, now: datetime) -> AirportDelaySignal | None:
        try:
            flights = self._flights.search(dep_iata=code, limit=self._sample_size)
        except Exception:
            logger.warning("Airport delay lookup failed for %s", code, exc_info=True)
            return None
        delays = [d for d in (_departure_delay_minutes(f) for f in flights or []) if d is not None]
        if len(delays) < self._min_samples:
            return None
        return AirportDelaySignal(
            airport=code,
            sample_size=len(delays),
            average_delay_minutes=round(mean(delays), 1),
            delayed_share=round(sum(1 for d in delays if d >= DELAYED_THRESHOLD_MINUTES) / len(delays), 3),
            observed_at=now,
        )
