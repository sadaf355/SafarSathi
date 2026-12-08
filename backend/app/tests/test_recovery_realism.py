"""Recovery realism: providers that behave like real inventory, and rebooking that
respects the dates the traveler planned.

Each test pins a problem found while building the stacked-disruption work:
a rescheduled itinerary found no hotel at all; non-flight triggers offered a
single option; a cancelled return flight was rebooked days before the trip ended.
"""

from datetime import datetime, timedelta

import pytest

from app.engines.propagation_engine import PropagationEngine
from app.engines.recovery_engine import EARLY_DEPARTURE_THRESHOLD, RecoveryEngine
from app.engines.types import EngineEdge, EngineNode
from app.providers.base import ProviderAlternative
from app.providers.mock_activity_provider import MockActivityProvider
from app.providers.mock_flight_provider import MockFlightProvider
from app.providers.mock_hotel_provider import LAST_CHECK_IN_HOUR, MockHotelProvider
from app.providers.mock_transfer_provider import PICKUP_LEAD, MockTransferProvider

TRIP = "trip-ladakh-2025"


# --- providers ------------------------------------------------------------------


def test_a_hotel_takes_a_late_check_in_instead_of_vanishing():
    """The catalogue lists a 13:00 check-in. Once the itinerary has moved past it,
    the same properties must still be offered, with the later check-in."""
    late = datetime(2025, 9, 12, 15, 35)
    options = MockHotelProvider().get_alternatives("Leh", late)
    assert len(options) >= 3
    assert all(o.departure == late for o in options)


def test_a_hotel_keeps_its_standard_check_in_when_the_request_is_earlier():
    options = MockHotelProvider().get_alternatives("Leh", datetime(2025, 9, 12, 9, 0))
    assert {o.departure for o in options} == {datetime(2025, 9, 12, 13, 0)}


def test_reception_closing_is_a_deliberate_no_availability_case():
    assert MockHotelProvider().get_alternatives("Leh", datetime(2025, 9, 12, LAST_CHECK_IN_HOUR, 0)) == []
    assert MockHotelProvider().get_alternatives("Leh", datetime(2025, 9, 12, LAST_CHECK_IN_HOUR - 1, 59)) != []


def test_a_hotel_with_no_night_left_to_sell_is_not_offered():
    # The catalogue stays run to 16 Sep 11:00; checking in on the 16th at 10:00 leaves under 12 h.
    assert MockHotelProvider().get_alternatives("Leh", datetime(2025, 9, 16, 10, 0)) == []


def test_an_unlisted_town_gets_three_tiers_of_hotel_not_one():
    options = MockHotelProvider().get_alternatives("Somewhere New", datetime(2026, 3, 1, 14, 0))
    assert [o.tier for o in options] == ["standard", "premium", "budget"]
    assert len({o.cost for o in options}) == 3


def test_transfers_run_on_demand_after_the_listed_pickup_time_has_passed():
    after = datetime(2025, 9, 12, 16, 0)  # catalogue pickups are 11:50
    options = MockTransferProvider().get_alternatives("Leh (IXL)", after)
    assert len(options) >= 3
    assert all(o.departure == after + PICKUP_LEAD for o in options)
    assert all(o.arrival > o.departure for o in options)


def test_a_transfer_still_listed_for_the_future_keeps_its_time():
    options = MockTransferProvider().get_alternatives("Leh (IXL)", datetime(2025, 9, 12, 8, 0))
    assert {o.departure for o in options} == {datetime(2025, 9, 12, 11, 50)}


def test_unlisted_places_offer_three_transfers_and_three_activity_departures():
    after = datetime(2026, 3, 1, 9, 0)
    assert len(MockTransferProvider().get_alternatives("Elsewhere", after)) == 3
    activities = MockActivityProvider().get_alternatives("Elsewhere", after)
    assert len(activities) == 3
    assert len({o.departure for o in activities}) == 3
    assert all(o.departure > after for o in activities)


# --- non-flight triggers now offer a real choice ----------------------------------

TRIGGERS = [
    ("transfer-failure", "airport-transfer"),
    ("hotel-cancellation", "grand-dragon"),
    ("hotel-conflict", "grand-dragon"),
    ("activity-cancellation", "pangong-tour"),
]


@pytest.mark.parametrize("dtype,node", TRIGGERS)
def test_each_non_flight_trigger_offers_at_least_two_distinct_ranked_options(client, dtype, node):
    assert client.post(f"/api/trips/{TRIP}/disruptions", json={"type": dtype, "primaryNodeId": node}).status_code == 200
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    feasible = [o for o in options if o["feasible"]]
    assert len(feasible) >= 2
    assert len({o["name"] for o in feasible}) == len(feasible)
    assert len({o["costDelta"] for o in feasible}) >= 2, "options should differ, not be the same plan relabelled"
    scores = [o["score"] for o in feasible]
    assert scores == sorted(scores, reverse=True)


def test_a_cancelled_hotel_still_finds_a_hotel_after_the_flight_was_rescheduled(client):
    """The original bug: after the outbound flight is moved, the check-in moves to
    15:35 and the old catalogue had nothing after 13:00."""
    client.post(f"/api/trips/{TRIP}/disruptions", json={"type": "flight-delay", "primaryNodeId": "bom-del", "delayMinutes": 180})
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    client.post(f"/api/trips/{TRIP}/recovery/apply", json={"recoveryId": next(o for o in options if o["feasible"])["id"]})

    client.post(f"/api/trips/{TRIP}/disruptions", json={"type": "hotel-cancellation", "primaryNodeId": "grand-dragon"})
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    assert any(o["feasible"] for o in options), [o["name"] for o in options]


# --- rebooking respects the planned dates -------------------------------------------


def _rebooked_start(option, node_id):
    change = next(c for c in option["changes"] if c["nodeId"] == node_id)
    return datetime.fromisoformat(change["newStart"])


def test_a_cancelled_return_flight_is_rebooked_on_the_planned_day_not_days_earlier(client):
    client.post(f"/api/trips/{TRIP}/disruptions", json={"type": "flight-cancellation", "primaryNodeId": "leh-return"})
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    planned_day = datetime(2025, 9, 16)

    standard = [o for o in options if o["tag"] != "FLY EARLY"]
    assert standard, "plans that keep the planned date must exist"
    for option in standard:
        assert _rebooked_start(option, "leh-return") >= planned_day, option["name"]


def test_flying_home_early_is_offered_only_as_a_labelled_option_and_never_first(client):
    client.post(f"/api/trips/{TRIP}/disruptions", json={"type": "flight-cancellation", "primaryNodeId": "leh-return"})
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()

    early = [o for o in options if o["tag"] == "FLY EARLY"]
    assert early, "the earlier flights should still be available, clearly labelled"
    for option in early:
        assert option["name"].startswith("Fly home early")
        assert _rebooked_start(option, "leh-return") < datetime(2025, 9, 16)
        assert "cut short" in option["description"]
    assert options[0]["tag"] != "FLY EARLY"
    first_early = next(i for i, o in enumerate(options) if o["tag"] == "FLY EARLY")
    assert all(o["tag"] == "FLY EARLY" for o in options[first_early:]), "early plans follow every plan that keeps the dates"


# --- engine level: the threshold, with a provider whose flights we control ------------


class _Flights(MockFlightProvider):
    """Offers one flight per hour from `after`, so what the engine asks for is visible."""

    def __init__(self):
        super().__init__()
        self.asked_after: list[datetime] = []

    def get_alternatives(self, origin, destination, after, exclude_confirmation=None):
        self.asked_after.append(after)
        return [
            ProviderAlternative(
                id=f"f{i}", provider="TestAir", confirmation_hint=f"TA-{after:%d%H}{i}", origin=origin, destination=destination,
                departure=after + timedelta(hours=2 + i), arrival=after + timedelta(hours=3 + i), cost=5000 + i * 500,
                tier="standard", refundable=True, refund_percentage=0.5, cancellation_deadline_hours=4,
            )
            for i in range(2)
        ]


def _trip(return_start: datetime):
    nodes = [
        EngineNode("out", "flight", "Out", "A", datetime(2026, 5, 1, 8), datetime(2026, 5, 1, 10), cost=5000,
                   origin_code="AAA", destination_code="BBB", refundable=True, refund_percentage=0.5),
        EngineNode("back", "return", "Back", "B", return_start, return_start + timedelta(hours=2), cost=5000,
                   origin_code="BBB", destination_code="AAA", refundable=True, refund_percentage=0.5),
    ]
    return nodes, [EngineEdge("e", "out", "back", "soft", min_buffer_minutes=60)]


PREFS = {
    "costVsSpeed": 50, "disruptionVsComfort": 50,
    "recoveryPriorities": {"minimizeCost": False, "minimizeTime": False, "minimizeDisruption": True, "maximizeComfort": False},
}


def _plans(return_start):
    nodes, edges = _trip(return_start)
    detected = datetime(2026, 5, 1, 7, 0)
    impacts = PropagationEngine().propagate(nodes, edges, "back", "flight-cancellation", 0, detected).impacts
    flights = _Flights()
    engine = RecoveryEngine(flights, MockHotelProvider(), MockActivityProvider(), MockTransferProvider())
    return engine.generate_plans(nodes, edges, impacts, "back", "flight-cancellation", 0, detected, PREFS), flights


def test_search_starts_at_the_planned_day_and_offers_early_flights_separately():
    plans, flights = _plans(datetime(2026, 5, 5, 12, 0))
    floor = datetime(2026, 5, 5, 0, 0)
    assert floor in flights.asked_after
    standard = [p for p in plans if not p.key.startswith("flight-early-")]
    early = [p for p in plans if p.key.startswith("flight-early-")]
    assert standard and early
    assert all(a.new_scheduled_start >= floor for p in standard for a in p.actions if a.node_id == "back")
    assert all(a.new_scheduled_start < floor for p in early for a in p.actions if a.node_id == "back")
    assert len(early) <= 2


def test_no_early_option_when_the_difference_is_only_a_few_hours():
    # Planned for 05:00 the same day the upstream flight lands: earliest is within 12 h of the floor.
    plans, _ = _plans(datetime(2026, 5, 1, 14, 0))
    assert not [p for p in plans if p.key.startswith("flight-early-")]
    assert EARLY_DEPARTURE_THRESHOLD == timedelta(hours=12)
