from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from app.providers.base import ProviderFailureError, CancellationPolicy, ProviderAlternative, TransferProvider
from app.core.pipeline_trace import traced

# A cab can be on the road this soon after it is booked.
PICKUP_LEAD = timedelta(minutes=30)


def _on_demand_transfers(options: list[ProviderAlternative], after: datetime) -> list[ProviderAlternative]:
    """Transfers run on demand, not to a fixed timetable: when the itinerary has
    moved past a listed pickup, the same service picks up shortly after the
    requested time instead of disappearing from the results."""
    earliest = after + PICKUP_LEAD
    shifted = []
    for option in options:
        if option.departure >= after:
            shifted.append(option)
            continue
        duration = option.arrival - option.departure
        shifted.append(replace(option, departure=earliest, arrival=earliest + duration))
    return shifted


def _generic_transfers(location: str, after: datetime) -> list[ProviderAlternative]:
    tiers = [
        ("Express Cab Service", "ECS-101", 1800, "standard", 0.5, 2),
        ("City Premium Chauffeur", "CPC-102", 3200, "premium", 0.8, 4),
        ("Shared Shuttle", "SSH-103", 650, "budget", 0.0, 1),
    ]
    return [
        ProviderAlternative(
            id=f"transfer-sim-{i + 1}-{location}",
            provider=name,
            confirmation_hint=code,
            origin=location,
            destination=location,
            departure=after + PICKUP_LEAD * (i + 1),
            arrival=after + PICKUP_LEAD * (i + 1) + timedelta(minutes=45 + 15 * i),
            cost=cost,
            tier=tier,
            refundable=refund > 0,
            refund_percentage=refund,
            cancellation_deadline_hours=deadline,
        )
        for i, (name, code, cost, tier, refund, deadline) in enumerate(tiers)
    ]

_CATALOGUE: dict[str, list[ProviderAlternative]] = {
    "Leh (IXL)": [
        ProviderAlternative(
            id="transfer-mmt",
            provider="MakeMyTrip Transfers",
            confirmation_hint="MMT-TR-882",
            origin="Leh (IXL)",
            destination="Hotel",
            departure=datetime(2025, 9, 12, 11, 50),
            arrival=datetime(2025, 9, 12, 12, 30),
            cost=1200,
            tier="standard",
            refundable=True,
            refund_percentage=0.5,
            cancellation_deadline_hours=2,
        ),
        ProviderAlternative(
            id="transfer-local-taxi",
            provider="Leh Local Taxi Union",
            confirmation_hint="LLT-119",
            origin="Leh (IXL)",
            destination="Hotel",
            departure=datetime(2025, 9, 12, 11, 50),
            arrival=datetime(2025, 9, 12, 12, 30),
            cost=900,
            tier="standard",
            refundable=False,
            refund_percentage=0.0,
            cancellation_deadline_hours=0,
        ),
    ],
}


# Extra simulated services, so a failed transfer leaves a real choice of tiers.
_CATALOGUE["Leh (IXL)"].extend([
    ProviderAlternative(
        id="transfer-himalaya-premium", provider="Himalaya Premium Cars", confirmation_hint="HPC-557",
        origin="Leh (IXL)", destination="Hotel", departure=datetime(2025, 9, 12, 11, 50), arrival=datetime(2025, 9, 12, 12, 25),
        cost=2400, tier="premium", refundable=True, refund_percentage=0.8, cancellation_deadline_hours=4,
    ),
    ProviderAlternative(
        id="transfer-airport-shuttle", provider="Shared Airport Shuttle", confirmation_hint="SAS-204",
        origin="Leh (IXL)", destination="Hotel", departure=datetime(2025, 9, 12, 11, 50), arrival=datetime(2025, 9, 12, 12, 45),
        cost=450, tier="budget", refundable=False, refund_percentage=0.0, cancellation_deadline_hours=1,
    ),
])


class MockTransferProvider(TransferProvider):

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

    @traced("provider", "Transfer inventory (simulated catalogue)", detail=lambda r, a, k: {"provider": type(a[0]).__name__, "alternatives": len(r), "dataSource": "simulated"})
    def get_alternatives(self, location: str, after: datetime) -> list[ProviderAlternative]:
        self._maybe_fail()
        if self.failure_mode == "empty":
            return []
        options = _CATALOGUE.get(location, [])
        if not options and self.failure_mode is None and location:
            options = _generic_transfers(location, after)
        return _on_demand_transfers(options, after)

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
                refund_percentage=0.5,
                cancellation_deadline_hours=2,
                description="Free cancellation up to 2h before pickup.",
            )
        return CancellationPolicy(
            booking.refundable,
            booking.refund_percentage,
            booking.cancellation_deadline_hours,
            "Free cancellation up to 2h before pickup." if booking.refundable else "Non-refundable.",
        )
