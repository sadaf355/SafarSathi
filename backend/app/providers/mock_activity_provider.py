from __future__ import annotations

from datetime import datetime, timedelta

from app.providers.base import ProviderFailureError, ActivityProvider, CancellationPolicy, ProviderAlternative
from app.core.pipeline_trace import traced

def _generic_activities(location: str, after: datetime) -> list[ProviderAlternative]:
    """Three departures across the next two days for a place the catalogue does not list."""
    slots = [
        ("City Heritage Tours", "CHT-101", 1, 2, 4, 2500, "standard", 24),
        ("Local Experiences Co", "LEC-102", 1, 8, 4, 1800, "budget", 12),
        ("Signature Journeys", "SJT-103", 2, 3, 5, 4200, "premium", 48),
    ]
    return [
        ProviderAlternative(
            id=f"activity-sim-{i + 1}-{location}",
            provider=name,
            confirmation_hint=code,
            origin=location,
            destination=location,
            departure=after + timedelta(days=day, hours=start),
            arrival=after + timedelta(days=day, hours=start + length),
            cost=cost,
            tier=tier,
            refundable=False,
            refund_percentage=0.0,
            cancellation_deadline_hours=deadline,
        )
        for i, (name, code, day, start, length, cost, tier, deadline) in enumerate(slots)
    ]

_CATALOGUE: dict[str, list[ProviderAlternative]] = {
    "Pangong Tso": [
        ProviderAlternative(
            id="activity-pangong-day2",
            provider="Ladakh Adventures",
            confirmation_hint="LA-PG-441",
            origin="Leh",
            destination="Pangong Tso",
            departure=datetime(2025, 9, 13, 6, 0),
            arrival=datetime(2025, 9, 13, 18, 0),
            cost=4800,
            tier="standard",
            refundable=False,
            refund_percentage=0.0,
            cancellation_deadline_hours=24,
        ),
        ProviderAlternative(
            id="activity-pangong-day3",
            provider="Ladakh Adventures",
            confirmation_hint="LA-PG-442",
            origin="Leh",
            destination="Pangong Tso",
            departure=datetime(2025, 9, 14, 6, 0),
            arrival=datetime(2025, 9, 14, 18, 0),
            cost=4800,
            tier="standard",
            refundable=False,
            refund_percentage=0.0,
            cancellation_deadline_hours=24,
        ),
    ],
}


# Extra simulated operators/departures, so a cancelled tour leaves a real choice.
_CATALOGUE["Pangong Tso"].extend([
    ProviderAlternative(
        id="pangong-nomad", provider="Nomad Expeditions", confirmation_hint="NE-PG-110",
        origin="Pangong Tso", destination="Pangong Tso", departure=datetime(2025, 9, 13, 7, 0), arrival=datetime(2025, 9, 13, 18, 0),
        cost=4200, tier="budget", refundable=False, refund_percentage=0.0, cancellation_deadline_hours=24,
    ),
    ProviderAlternative(
        id="pangong-premium-camp", provider="Pangong Premium Day Experience", confirmation_hint="PPD-771",
        origin="Pangong Tso", destination="Pangong Tso", departure=datetime(2025, 9, 14, 6, 0), arrival=datetime(2025, 9, 14, 18, 0),
        cost=6900, tier="premium", refundable=True, refund_percentage=0.5, cancellation_deadline_hours=48,
    ),
])


class MockActivityProvider(ActivityProvider):

    def __init__(self, failure_mode: str | None = None):
        """failure_mode is injectable for resilience tests: ``timeout`` raises
        ProviderFailureError and ``empty`` makes search return no alternatives."""
        if failure_mode not in (None, "timeout", "empty"):
            raise ValueError("failure_mode must be None, 'timeout', or 'empty'")
        self.failure_mode = failure_mode

    def _maybe_fail(self) -> None:
        if self.failure_mode == "timeout":
            raise ProviderFailureError(self.__class__.__name__, "provider request timed out", "timeout")

    def search(self, location: str, date: str) -> list[ProviderAlternative]:
        self._maybe_fail()
        if self.failure_mode == "empty":
            return []
        return list(_CATALOGUE.get(location, []))

    @traced("provider", "Activity inventory (simulated catalogue)", detail=lambda r, a, k: {"provider": type(a[0]).__name__, "alternatives": len(r), "dataSource": "simulated"})
    def get_alternatives(self, location: str, after: datetime) -> list[ProviderAlternative]:
        self._maybe_fail()
        if self.failure_mode == "empty":
            return []
        options = _CATALOGUE.get(location, [])
        if not options and self.failure_mode is None and location:
            options = _generic_activities(location, after)
        return sorted(
            [o for o in options if o.departure >= after], key=lambda o: o.departure
        )

    def get_booking(self, confirmation: str) -> ProviderAlternative | None:
        for options in _CATALOGUE.values():
            for option in options:
                if option.confirmation_hint == confirmation:
                    return option
        return None

    def get_cancellation_policy(self, confirmation: str) -> CancellationPolicy:
        booking = self.get_booking(confirmation)
        if not booking:
            return CancellationPolicy(
                refundable=False,
                refund_percentage=0.0,
                cancellation_deadline_hours=24,
                description="Strict. No refund within 24h of departure.",
            )
        return CancellationPolicy(
            booking.refundable,
            booking.refund_percentage,
            booking.cancellation_deadline_hours,
            "Strict. No refund within 24h of departure.",
        )
