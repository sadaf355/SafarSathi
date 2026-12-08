"""Applying a budget recommendation: it needs a human's yes, it can only do what the
optimizer offered, and it leaves the itinerary a valid connected chain."""

import pytest

from app.engines.graph_engine import GraphEngine
from app.tests.test_auth import _auth_header, _register

SEEDED = "trip-ladakh-2025"


def _plan(client, **overrides):
    body = {"destination": "Ladakh", "startDate": "2026-06-12", "interests": ["Adventure"]}
    body.update(overrides)
    return client.post("/api/planner/generate", json=body).json()["trip"]["id"]


def _trip(client, trip_id):
    return client.get(f"/api/trips/{trip_id}").json()


def _node(trip, title):
    return next(n for n in trip["nodes"] if n["title"] == title)


def _apply(client, trip_id, node_id, kind, new_title=None, confirm=True, headers=None):
    body = {"nodeId": node_id, "kind": kind, "confirm": confirm}
    if new_title:
        body["newTitle"] = new_title
    return client.post(f"/api/trips/{trip_id}/budget/apply", json=body, headers=headers or {})


def _valid_chain(trip):
    ids = [n["id"] for n in trip["nodes"]]
    graph = GraphEngine(ids, [(e["source"], e["target"]) for e in trip["edges"]])
    return graph.validate_graph() == []


def _signature(trip):
    return (
        trip["tripValue"], len(trip["nodes"]), len(trip["edges"]),
        sorted((n["id"], n["title"], n["cost"]) for n in trip["nodes"]),
    )


# --- confirmation ------------------------------------------------------------------


def test_nothing_changes_without_an_explicit_confirmation(client):
    trip_id = _plan(client)
    before = _signature(_trip(client, trip_id))
    node = _node(_trip(client, trip_id), "Pangong Lake Kayaking")
    resp = _apply(client, trip_id, node["id"], "swap", "Pangong Lake", confirm=False)
    assert resp.status_code == 400 and "confirmation" in resp.json()["detail"].lower()
    assert _signature(_trip(client, trip_id)) == before


# --- swap ----------------------------------------------------------------------------


def test_a_swap_changes_only_the_activity_and_the_money(client):
    trip_id = _plan(client)
    before = _trip(client, trip_id)
    node = _node(before, "Pangong Lake Kayaking")
    resp = _apply(client, trip_id, node["id"], "swap", "Pangong Lake")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "swap" and body["title"] == "Pangong Lake Kayaking" and body["newTitle"] == "Pangong Lake"
    assert body["saving"] == 800

    after = _trip(client, trip_id)
    swapped = next(n for n in after["nodes"] if n["id"] == node["id"])
    assert swapped["title"] == "Pangong Lake" and swapped["cost"] == 1000
    assert "afternoon" in swapped["description"].lower()
    # Same slot: timing, graph and every other booking untouched.
    assert (swapped["scheduledStart"], swapped["scheduledEnd"]) == (node["scheduledStart"], node["scheduledEnd"])
    assert [e["id"] for e in after["edges"]] == [e["id"] for e in before["edges"]]
    assert after["tripValue"] == before["tripValue"] - 800
    assert body["trip"]["tripValue"] == after["tripValue"]
    assert sum(n["cost"] for n in after["nodes"]) == sum(n["cost"] for n in before["nodes"]) - 800


def test_the_budget_figure_follows_an_applied_swap(client):
    trip_id = _plan(client)
    total = lambda: client.get(f"/api/trips/{trip_id}/budget", params={"budget": 1}).json()["totalCost"]
    start = total()
    _apply(client, trip_id, _node(_trip(client, trip_id), "Pangong Lake Kayaking")["id"], "swap", "Pangong Lake")
    assert total() == start - 800


# --- drop ----------------------------------------------------------------------------


def test_a_drop_removes_the_activity_and_keeps_the_chain_connected(client):
    trip_id = _plan(client)
    before = _trip(client, trip_id)
    node = next(n for n in before["nodes"] if n["category"] == "activity" and n["cost"] > 0)
    resp = _apply(client, trip_id, node["id"], "drop")
    assert resp.status_code == 200, resp.text

    after = _trip(client, trip_id)
    assert node["id"] not in {n["id"] for n in after["nodes"]}
    assert len(after["nodes"]) == len(before["nodes"]) - 1
    # one in, one out: two edges removed, one bridge added
    assert len(after["edges"]) == len(before["edges"]) - 1
    assert _valid_chain(after)
    assert not [e for e in after["edges"] if node["id"] in (e["source"], e["target"])]
    assert after["tripValue"] == before["tripValue"] - node["cost"]
    # every node still has a path from the first one: nothing was orphaned
    sources = {e["source"] for e in after["edges"]}
    targets = {e["target"] for e in after["edges"]}
    assert len(targets) == len(after["nodes"]) - 1 and len(sources) == len(after["nodes"]) - 1


def test_every_flight_is_still_fed_by_a_hard_edge_after_any_drop(client):
    """Dropping activities must never weaken a flight's hard connection: after each
    drop, an edge is hard exactly when it leads into a flight."""
    trip_id = _plan(client)
    while True:
        trip = _trip(client, trip_id)
        droppable = next((n for n in trip["nodes"] if n["category"] == "activity" and n["cost"] > 0), None)
        if droppable is None:
            break
        assert _apply(client, trip_id, droppable["id"], "drop").status_code == 200
        after = _trip(client, trip_id)
        assert _valid_chain(after)
        for edge in after["edges"]:
            target = next(n for n in after["nodes"] if n["id"] == edge["target"])
            assert (edge["dependencyType"] == "hard") == (target["category"] in ("flight", "return")), edge


def test_a_planned_trip_still_reacts_to_a_delay_after_a_drop(client):
    trip_id = _plan(client)
    trip = _trip(client, trip_id)
    activity = next(n for n in trip["nodes"] if n["category"] == "activity" and n["cost"] > 0)
    assert _apply(client, trip_id, activity["id"], "drop").status_code == 200
    first = next(n for n in _trip(client, trip_id)["nodes"] if n["category"] == "flight")
    resp = client.post(f"/api/trips/{trip_id}/disruptions", json={"type": "flight-delay", "primaryNodeId": first["id"], "delayMinutes": 120})
    assert resp.status_code == 200 and resp.json()["tripHealthScore"] <= 100


# --- refusals -------------------------------------------------------------------------


def test_a_more_expensive_swap_is_refused(client):
    trip_id = _plan(client, interests=[])
    node = _node(_trip(client, trip_id), "Pangong Lake")  # its alternative (kayaking) costs MORE
    resp = _apply(client, trip_id, node["id"], "swap", "Pangong Lake Kayaking")
    assert resp.status_code == 422 and "not an available saving" in resp.json()["detail"]


@pytest.mark.parametrize("title", ["Nonexistent Activity", "", None])
def test_a_swap_to_something_that_is_not_an_offered_alternative_is_refused(client, title):
    trip_id = _plan(client)
    node = _node(_trip(client, trip_id), "Pangong Lake Kayaking")
    assert _apply(client, trip_id, node["id"], "swap", title).status_code == 422


def test_only_optional_activities_can_be_changed(client):
    trip_id = _plan(client)
    trip = _trip(client, trip_id)
    for category in ("flight", "return", "transfer", "hotel"):
        node = next(n for n in trip["nodes"] if n["category"] == category)
        assert _apply(client, trip_id, node["id"], "drop").status_code == 422, category


def test_a_free_activity_has_nothing_to_drop(client):
    trip_id = _plan(client, interests=[])
    free = next(n for n in _trip(client, trip_id)["nodes"] if n["category"] == "activity" and n["cost"] == 0)
    assert _apply(client, trip_id, free["id"], "drop").status_code == 422


def test_nothing_can_be_applied_while_a_disruption_is_active(client):
    trip_id = _plan(client)
    trip = _trip(client, trip_id)
    flight = next(n for n in trip["nodes"] if n["category"] == "flight")
    client.post(f"/api/trips/{trip_id}/disruptions", json={"type": "flight-delay", "primaryNodeId": flight["id"], "delayMinutes": 60})
    before = _signature(_trip(client, trip_id))
    node = _node(_trip(client, trip_id), "Pangong Lake Kayaking")
    resp = _apply(client, trip_id, node["id"], "swap", "Pangong Lake")
    assert resp.status_code == 409 and "disruption" in resp.json()["detail"]
    assert _signature(_trip(client, trip_id)) == before


def test_unknown_trip_and_booking_are_404(client):
    trip_id = _plan(client)
    assert _apply(client, "nope", "x", "drop").status_code == 404
    assert _apply(client, trip_id, "no-such-node", "drop").status_code == 404


def test_another_traveler_cannot_change_my_trip(client):
    trip_id = _plan(client)
    node = _node(_trip(client, trip_id), "Pangong Lake Kayaking")
    other = _register(client)
    resp = _apply(client, trip_id, node["id"], "swap", "Pangong Lake", headers=_auth_header(other["token"]))
    assert resp.status_code == 404
    assert _node(_trip(client, trip_id), "Pangong Lake Kayaking")["cost"] == 1800


# --- the loop a traveler actually does ------------------------------------------------


def test_applying_the_recommendations_one_by_one_closes_a_fixable_gap(client):
    trip_id = _plan(client)
    total = client.get(f"/api/trips/{trip_id}/budget", params={"budget": 1}).json()["totalCost"]
    budget = total - 1500  # a gap the optional activities can close
    plan = client.get(f"/api/trips/{trip_id}/budget", params={"budget": budget}).json()
    assert plan["status"] == "fixable"

    for move in plan["recommended"]:
        resp = _apply(client, trip_id, move["nodeId"], move["kind"], move.get("newTitle"))
        assert resp.status_code == 200, resp.text

    after = client.get(f"/api/trips/{trip_id}/budget", params={"budget": budget}).json()
    assert after["status"] == "within_budget" and after["totalCost"] <= budget
    assert _valid_chain(_trip(client, trip_id))


def test_a_seeded_trip_can_have_an_activity_dropped_and_then_reset(client):
    before = _trip(client, SEEDED)
    node = _node(before, "Nubra Valley Excursion")
    assert _apply(client, SEEDED, node["id"], "drop").status_code == 200
    after = _trip(client, SEEDED)
    assert len(after["nodes"]) == len(before["nodes"]) - 1 and _valid_chain(after)
    assert client.post(f"/api/trips/{SEEDED}/reset").status_code == 200
    assert _signature(_trip(client, SEEDED)) == _signature(before)


# --- where the costs come from --------------------------------------------------------


def test_the_budget_says_how_much_of_the_total_is_an_estimate(client):
    planned = client.get(f"/api/trips/{_plan(client)}/budget", params={"budget": 50000}).json()
    assert planned["estimatedCost"] == planned["totalCost"] and planned["bookedCost"] == 0
    seeded = client.get(f"/api/trips/{SEEDED}/budget", params={"budget": 50000}).json()
    assert seeded["bookedCost"] == seeded["totalCost"] and seeded["estimatedCost"] == 0
    assert seeded["estimatedCost"] + seeded["bookedCost"] == seeded["totalCost"]
