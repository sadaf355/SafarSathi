"""Recovery coordination for the NON-flight triggers (transfer, hotel, activity).

The Flow doc used to say these paths are weaker than the flight path because
they do not coordinate the rest of the itinerary. They do: every trigger runs
through the same single-rebook path, which re-simulates the whole graph and
reschedules any activity the replacement puts in conflict. These tests pin that
down so the claim stays true.
"""

from datetime import datetime

import pytest

from app.engines.propagation_engine import PropagationEngine
from app.engines.recovery_engine import RecoveryEngine
from app.engines.types import EngineEdge, EngineNode
from app.providers.base import ActivityProvider, CancellationPolicy, ProviderAlternative, TransferProvider
from app.providers.mock_flight_provider import MockFlightProvider
from app.providers.mock_hotel_provider import MockHotelProvider
from app.providers.mock_activity_provider import MockActivityProvider
from app.providers.mock_transfer_provider import MockTransferProvider

TRIP = "trip-ladakh-2025"
PREFS = {
    "costVsSpeed": 50,
    "disruptionVsComfort": 50,
    "recoveryPriorities": {"minimizeCost": False, "minimizeTime": False, "minimizeDisruption": True, "maximizeComfort": False},
}

# (disruption type, booking, delay, whether the booking itself gets rebooked)
CASES = [
    ("transfer-failure", "airport-transfer", None, True),
    ("hotel-cancellation", "grand-dragon", None, True),
    ("hotel-conflict", "grand-dragon", None, True),
    ("activity-cancellation", "pangong-tour", None, True),
]


def _trip_state(client):
    t = client.get(f"/api/trips/{TRIP}").json()
    return {n["id"]: n["status"] for n in t["nodes"]}, t["healthScore"], t["status"]


@pytest.mark.parametrize("dtype,node,delay,rebooks", CASES)
def test_each_non_flight_trigger_produces_a_feasible_plan_and_recovers_the_trip(client, dtype, node, delay, rebooks):
    body = {"type": dtype, "primaryNodeId": node}
    if delay:
        body["delayMinutes"] = delay
    assert client.post(f"/api/trips/{TRIP}/disruptions", json=body).status_code == 200
    _, health_before, status_before = _trip_state(client)
    assert status_before == "disrupted"

    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    feasible = [o for o in options if o["feasible"]]
    assert feasible, "a non-flight disruption must still get a feasible plan"
    best = feasible[0]
    assert best["bookingsPreserved"] == best["totalBookings"]
    if rebooks:
        assert any(c["nodeId"] == node and c["changeType"] == "rebooked" for c in best["changes"])

    assert client.post(f"/api/trips/{TRIP}/recovery/apply", json={"recoveryId": best["id"]}).status_code == 200
    states, health_after, status_after = _trip_state(client)
    assert status_after == "recovered"
    assert health_after > health_before
    assert not [n for n, s in states.items() if s in ("broken", "cancelled", "at-risk")], states


def test_a_failed_transfer_puts_the_hotel_and_tour_at_risk_and_one_rebooking_clears_them(client):
    """The coordination, end to end: the downstream bookings are flagged because of
    the transfer, and are cleared by the plan that fixes the transfer."""
    client.post(f"/api/trips/{TRIP}/disruptions", json={"type": "transfer-failure", "primaryNodeId": "airport-transfer"})
    states, _, _ = _trip_state(client)
    assert states["airport-transfer"] == "broken"
    assert states["grand-dragon"] == "at-risk" and states["pangong-tour"] == "at-risk"

    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    best = next(o for o in options if o["feasible"])
    client.post(f"/api/trips/{TRIP}/recovery/apply", json={"recoveryId": best["id"]})
    states, _, _ = _trip_state(client)
    assert states["grand-dragon"] == "recovered" and states["pangong-tour"] == "recovered"


# --- engine level: a late replacement must force a downstream activity to move ----


class _LateTransfer(TransferProvider):
    """Offers a replacement transfer that arrives late enough to clash with the
    activity that follows it."""

    def search(self, location, date):
        return []

    def get_alternatives(self, location, after):
        return [
            ProviderAlternative(
                id="late-taxi", provider="Late Taxi", confirmation_hint="LATE",
                origin="", destination=location,
                departure=datetime(2025, 9, 13, 11, 0), arrival=datetime(2025, 9, 13, 13, 30),
                cost=1500, tier="standard", refundable=True, refund_percentage=0.5, cancellation_deadline_hours=12,
            )
        ]

    def get_booking(self, confirmation):
        return None

    def get_cancellation_policy(self, confirmation):
        return CancellationPolicy(True, 0.5, 12, "Test policy")


class _FlexibleActivities(ActivityProvider):
    def search(self, location, date):
        return []

    def get_alternatives(self, location, after):
        return [
            ProviderAlternative(
                id="act-later", provider="Tour Co", confirmation_hint="ACT",
                origin="", destination=location,
                departure=datetime(2025, 9, 13, 15, 0), arrival=datetime(2025, 9, 13, 17, 0),
                cost=900, tier="standard", refundable=True, refund_percentage=0.5, cancellation_deadline_hours=12,
            )
        ]

    def get_booking(self, confirmation):
        return None

    def get_cancellation_policy(self, confirmation):
        return CancellationPolicy(True, 0.5, 12, "Test policy")


def _transfer_graph(tour_flexible: bool = False):
    nodes = [
        EngineNode("transfer", "transfer", "Transfer", "Leh", datetime(2025, 9, 13, 9), datetime(2025, 9, 13, 10), cost=1200, refundable=True, refund_percentage=0.5),
        EngineNode("tour", "activity", "Tour", "Leh", datetime(2025, 9, 13, 11), datetime(2025, 9, 13, 13), cost=900, flexible=tour_flexible),
    ]
    edges = [EngineEdge("t-a", "transfer", "tour", "soft", min_buffer_minutes=30)]
    return nodes, edges


def test_transfer_triggered_plan_reschedules_the_inflexible_activity_a_late_replacement_would_clash_with():
    nodes, edges = _transfer_graph()
    detected = datetime(2025, 9, 13, 7, 0)
    impacts = PropagationEngine().propagate(nodes, edges, "transfer", "transfer-failure", 0, detected).impacts
    engine = RecoveryEngine(
        flight_provider=MockFlightProvider(), hotel_provider=MockHotelProvider(),
        activity_provider=_FlexibleActivities(), transfer_provider=_LateTransfer(),
    )
    plans = engine.generate_plans(nodes, edges, impacts, "transfer", "transfer-failure", 0, detected, PREFS)
    assert plans and plans[0].feasible
    by_node = {a.node_id: a for a in plans[0].actions}
    assert by_node["transfer"].change_type == "rebooked"
    assert by_node["tour"].change_type == "rescheduled", "the activity must move, not be left in conflict"


def test_a_flexible_activity_absorbs_a_late_transfer_instead_of_being_rescheduled():
    """The other half of the rule: a flexible booking just starts later, so it is
    left alone rather than churned into a new slot."""
    nodes, edges = _transfer_graph(tour_flexible=True)
    detected = datetime(2025, 9, 13, 7, 0)
    impacts = PropagationEngine().propagate(nodes, edges, "transfer", "transfer-failure", 0, detected).impacts
    engine = RecoveryEngine(
        flight_provider=MockFlightProvider(), hotel_provider=MockHotelProvider(),
        activity_provider=_FlexibleActivities(), transfer_provider=_LateTransfer(),
    )
    plans = engine.generate_plans(nodes, edges, impacts, "transfer", "transfer-failure", 0, detected, PREFS)
    assert plans and plans[0].feasible
    changed = {a.node_id: a.change_type for a in plans[0].actions if a.change_type != "preserved"}
    assert changed == {"transfer": "rebooked"}


def test_activity_triggered_plan_rebooks_only_the_activity():
    nodes, edges = _transfer_graph()
    detected = datetime(2025, 9, 13, 7, 0)
    impacts = PropagationEngine().propagate(nodes, edges, "tour", "activity-cancellation", 0, detected).impacts
    engine = RecoveryEngine(
        flight_provider=MockFlightProvider(), hotel_provider=MockHotelProvider(),
        activity_provider=_FlexibleActivities(), transfer_provider=MockTransferProvider(),
    )
    plans = engine.generate_plans(nodes, edges, impacts, "tour", "activity-cancellation", 0, detected, PREFS)
    assert plans and plans[0].feasible
    changed = {a.node_id: a.change_type for a in plans[0].actions if a.change_type != "preserved"}
    assert changed == {"tour": "rebooked"}
