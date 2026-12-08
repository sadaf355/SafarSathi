from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from app.providers.base import ProviderFailureError, CancellationPolicy, HotelProvider, ProviderAlternative
from app.core.pipeline_trace import traced

# Reception closes: a guest arriving at or after this hour finds nothing (a
# deliberate "no availability" case, not an accident of the catalogue's times).
LAST_CHECK_IN_HOUR = 22
# A property needs at least this much of its stay left to be worth offering.
MIN_REMAINING_STAY = timedelta(hours=12)


def _available_hotels(options: list[ProviderAlternative], check_in: datetime) -> list[ProviderAlternative]:
    """Hotels are on demand: a property that still has rooms takes a late
    check-in, so the offer's check-in is the requested time when that is later
    than the standard one. (The old catalogue only listed fixed check-in times and
    dropped everything once the itinerary had moved past them, so any rescheduled
    stay found no hotel at all.)"""
    if check_in.hour >= LAST_CHECK_IN_HOUR:
        return []
    available = []
    for option in options:
        if option.arrival - check_in < MIN_REMAINING_STAY:
            continue  # no night left to sell
        available.append(option if option.departure >= check_in else replace(option, departure=check_in))
    return available


def _generic_hotels(location: str, check_in: datetime) -> list[ProviderAlternative]:
    """Three tiers for a place the catalogue does not list, so there is a real choice."""
    tiers = [
        ("Grand Suites", "HGS-101", 9500, "standard", 0.75, 24),
        ("Residency Premium", "HRP-102", 14500, "premium", 0.85, 48),
        ("Budget Inn", "HBI-103", 5200, "budget", 0.0, 12),
    ]
    return [
        ProviderAlternative(
            id=f"hotel-sim-{i + 1}-{location}",
            provider=f"{location} {name}",
            confirmation_hint=code,
            origin=location,
            destination=location,
            departure=check_in,
            arrival=check_in + timedelta(days=2),
            cost=cost,
            tier=tier,
            refundable=refund > 0,
            refund_percentage=refund,
            cancellation_deadline_hours=deadline,
        )
        for i, (name, code, cost, tier, refund, deadline) in enumerate(tiers)
    ]

_CATALOGUE: dict[str, list[ProviderAlternative]] = {
    "Leh": [
        ProviderAlternative(
            id="hotel-grand-dragon",
            provider="Grand Dragon Ladakh",
            confirmation_hint="GDL-8843",
            origin="Leh",
            destination="Leh",
            departure=datetime(2025, 9, 12, 13, 0),
            arrival=datetime(2025, 9, 16, 11, 0),
            cost=14400,
            tier="standard",
            refundable=True,
            refund_percentage=0.75,
            cancellation_deadline_hours=48,
        ),
        ProviderAlternative(
            id="hotel-lchang-nang",
            provider="The Lchang Nang Retreat",
            confirmation_hint="LNR-2291",
            origin="Leh",
            destination="Leh",
            departure=datetime(2025, 9, 12, 13, 0),
            arrival=datetime(2025, 9, 16, 11, 0),
            cost=16800,
            tier="premium",
            refundable=True,
            refund_percentage=0.9,
            cancellation_deadline_hours=24,
        ),
    ],
}


# Extra simulated properties, so a cancelled hotel leaves a real choice of tiers.
_CATALOGUE["Leh"].extend([
    ProviderAlternative(
        id="hotel-ladakh-heights", provider="Ladakh Heights Hotel", confirmation_hint="LHH-3306",
        origin="Leh", destination="Leh", departure=datetime(2025, 9, 12, 13, 0), arrival=datetime(2025, 9, 16, 11, 0),
        cost=8600, tier="budget", refundable=True, refund_percentage=0.5, cancellation_deadline_hours=24,
    ),
    ProviderAlternative(
        id="hotel-zanskar-lodge", provider="Zanskar Valley Lodge", confirmation_hint="ZVL-4127",
        origin="Leh", destination="Leh", departure=datetime(2025, 9, 12, 13, 0), arrival=datetime(2025, 9, 16, 11, 0),
        cost=12500, tier="standard", refundable=True, refund_percentage=0.75, cancellation_deadline_hours=48,
    ),
])


class MockHotelProvider(HotelProvider):

    def __init__(self, failure_mode: str | None = None):
        """failure_mode is injectable for resilience tests: ``timeout`` raises
        ProviderFailureError and ``empty`` makes search return no alternatives."""
        if failure_mode not in (None, "timeout", "empty"):
            raise ValueError("failure_mode must be None, 'timeout', or 'empty'")
        self.failure_mode = failure_mode

    def _maybe_fail(self) -> None:
        if self.failure_mode == "timeout":
            raise ProviderFailureError(self.__class__.__name__, "provider request timed out", "timeout")

    def search(self, location: str, check_in: str) -> list[ProviderAlternative]:
        self._maybe_fail()
        if self.failure_mode == "empty":
            return []
        return list(_CATALOGUE.get(location, []))

    @traced("provider", "Hotel inventory (simulated catalogue)", detail=lambda r, a, k: {"provider": type(a[0]).__name__, "alternatives": len(r), "dataSource": "simulated"})
    def get_alternatives(self, location: str, check_in: datetime) -> list[ProviderAlternative]:
        self._maybe_fail()
        if self.failure_mode == "empty":
            return []
        options = _CATALOGUE.get(location, [])
        if not options and self.failure_mode is None and location:
            options = _generic_hotels(location, check_in)
        return _available_hotels(options, check_in)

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
                refundable=True,
                refund_percentage=0.75,
                cancellation_deadline_hours=24,
                description="Free change up to 24h before check-in.",
            )
        return CancellationPolicy(
            booking.refundable,
            booking.refund_percentage,
            booking.cancellation_deadline_hours,
            f"Free change up to {booking.cancellation_deadline_hours}h before check-in.",
        )
