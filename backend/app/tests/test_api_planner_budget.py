from app.tests.test_auth import _auth_header, _register

PLAN = {"destination": "Ladakh", "startDate": "2026-06-12", "name": "Adventure week", "budget": 60000,
        "interests": ["Adventure", "Photography"]}


def _generate(client, **overrides):
    return client.post("/api/planner/generate", json={**PLAN, **overrides})


def test_options_lists_destinations_and_interests(client):
    body = client.get("/api/planner/options").json()
    by_name = {d["name"]: d for d in body["destinations"]}
    assert set(by_name) == {"Goa", "Kerala", "Ladakh", "Rajasthan"}
    assert by_name["Ladakh"]["lengthDays"] == 6 and by_name["Ladakh"]["minDays"] == 5
    assert by_name["Goa"]["origin"] == "Mumbai" and {o["city"] for o in by_name["Goa"]["origins"]} == {"Mumbai", "Delhi", "Bengaluru"}
    assert all("estimate" in d["costNote"].lower() for d in body["destinations"])
    assert "Adventure" in body["interests"]


def test_generate_creates_a_real_trip_with_a_valid_graph(client):
    resp = _generate(client)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    trip = body["trip"]

    assert trip["name"] == "Adventure week"
    assert trip["route"] == "Delhi → Leh"
    assert trip["startDate"] == "12 Jun 2026" and trip["endDate"] == "17 Jun 2026"
    assert len(trip["nodes"]) == 18 and len(trip["edges"]) == 17
    assert all(n["status"] == "healthy" for n in trip["nodes"])
    assert trip["tripValue"] == body["estimatedCost"]
    assert trip["resettable"] is False

    # It is a normal trip afterwards: listed, fetchable, with a graph.
    listed = {t["id"] for t in client.get("/api/trips").json()}
    assert trip["id"] in listed
    graph = client.get(f"/api/trips/{trip['id']}/graph")
    assert graph.status_code == 200 and len(graph.json()["nodes"]) == 18


def test_personalization_is_visible_in_titles_trace_and_ids(client):
    body = _generate(client).json()
    titles = {n["id"]: n["title"] for n in body["trip"]["nodes"]}
    assert "Pangong Lake Kayaking" in titles.values()
    assert len(body["personalizedNodeIds"]) >= 1
    assert all(i in titles for i in body["personalizedNodeIds"])
    assert any("swapped" in line for line in body["planningTrace"])
    descriptions = {n["title"]: n["description"] for n in body["trip"]["nodes"]}
    assert "kayak" in descriptions["Pangong Lake Kayaking"].lower()


def test_planned_trip_is_honest_about_not_being_booked(client):
    nodes = _generate(client).json()["trip"]["nodes"]
    assert all(n["provider"] == "Planner estimate" for n in nodes)
    assert all(not n["confirmation"] for n in nodes)
    assert all(n["refundable"] is False for n in nodes)


def test_budget_flag_on_generate(client):
    assert _generate(client, budget=1000).json()["withinBudget"] is False
    assert _generate(client, budget=900000).json()["withinBudget"] is True
    assert _generate(client, budget=None).json()["withinBudget"] is None


def test_the_disruption_engine_works_on_a_planned_trip(client):
    trip = _generate(client, interests=[]).json()["trip"]
    flight = next(n for n in trip["nodes"] if n["category"] == "flight")
    resp = client.post(
        f"/api/trips/{trip['id']}/disruptions",
        json={"type": "flight-delay", "primaryNodeId": flight["id"], "delayMinutes": 240},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    statuses = {i["nodeId"]: i["status"] for i in body["impacts"]}
    assert statuses[flight["id"]] == "delayed"
    assert body["tripHealthScore"] < 100
    # The cascade is bounded: the overnight gaps absorb the delay, so the end of
    # the trip is not collateral damage of a morning delay on day 1.
    last = max(trip["nodes"], key=lambda n: n["scheduledStart"])
    assert statuses[last["id"]] == "healthy"


def test_unsupported_destination_is_a_400_listing_what_is_supported(client):
    resp = _generate(client, destination="Atlantis")
    assert resp.status_code == 400
    assert "Ladakh" in resp.json()["detail"]


def test_validation_rejects_bad_input(client):
    assert _generate(client, startDate="not-a-date").status_code == 422
    assert _generate(client, budget=-5).status_code == 422
    assert _generate(client, interests=["x"] * 9).status_code == 422
    assert client.post("/api/planner/generate", json={"startDate": "2026-06-12"}).status_code == 422


def test_budget_endpoint_reports_an_unachievable_budget_honestly(client):
    """The default Ladakh plan costs 59,300 and only 2,900 of it is optional
    activities, so a 50,000 budget cannot be met - and the API must say so
    instead of pretending the recommendations close the gap."""
    trip = _generate(client, interests=[]).json()
    resp = client.get(f"/api/trips/{trip['trip']['id']}/budget", params={"budget": 50000})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["totalCost"] == trip["estimatedCost"] == 59300
    assert body["gap"] == 9300
    assert body["status"] == "unachievable"
    assert body["remainingGap"] > 0
    assert body["fixedCost"] + body["flexibleCost"] == body["totalCost"]
    assert body["flexibleCost"] == 2900
    assert abs(sum(c["share"] for c in body["categories"]) - 1) < 0.01
    assert body["recommended"] and all(m["saving"] > 0 and m["tradeoff"] for m in body["recommended"])


def test_budget_endpoint_closes_a_small_gap_with_real_moves(client):
    trip = _generate(client, interests=[]).json()
    body = client.get(f"/api/trips/{trip['trip']['id']}/budget", params={"budget": 58000}).json()
    assert body["status"] == "fixable"
    assert body["remainingGap"] == 0
    assert body["projectedTotal"] <= 58000
    node_ids = {n["id"] for n in trip["trip"]["nodes"]}
    assert all(m["nodeId"] in node_ids for m in body["recommended"])


def test_budget_finds_swaps_on_a_personalized_trip(client):
    """An Adventure plan puts pricier activities in; the budget engine should
    offer the original, cheaper activity as a swap."""
    trip = _generate(client, interests=["Adventure"]).json()["trip"]
    body = client.get(f"/api/trips/{trip['id']}/budget", params={"budget": 1}).json()
    swaps = {m["title"]: m["newTitle"] for m in body["options"] if m["kind"] == "swap"}
    assert swaps.get("Pangong Lake Kayaking") == "Pangong Lake"


def test_budget_within_budget_has_no_recommendations(client):
    trip_id = _generate(client).json()["trip"]["id"]
    body = client.get(f"/api/trips/{trip_id}/budget", params={"budget": 900000}).json()
    assert body["status"] == "within_budget" and body["recommended"] == []


def test_budget_works_on_the_seeded_trip_too(client):
    resp = client.get("/api/trips/trip-ladakh-2025/budget", params={"budget": 10000})
    assert resp.status_code == 200
    assert resp.json()["totalCost"] > 10000


def test_budget_requires_a_positive_amount_and_a_known_trip(client):
    assert client.get("/api/trips/trip-ladakh-2025/budget").status_code == 422
    assert client.get("/api/trips/trip-ladakh-2025/budget", params={"budget": 0}).status_code == 422
    assert client.get("/api/trips/nope/budget", params={"budget": 1000}).status_code == 404


def test_other_travelers_cannot_read_or_budget_a_planned_trip(client):
    trip_id = _generate(client).json()["trip"]["id"]
    other = _register(client)
    headers = _auth_header(other["token"])
    assert client.get(f"/api/trips/{trip_id}/budget", params={"budget": 5000}, headers=headers).status_code == 404
    assert client.get(f"/api/trips/{trip_id}", headers=headers).status_code == 404


def test_a_registered_traveler_owns_the_trip_they_plan(client):
    me = _register(client, email="planner@example.com")
    headers = _auth_header(me["token"])
    trip_id = client.post("/api/planner/generate", json=PLAN, headers=headers).json()["trip"]["id"]
    mine = {t["id"] for t in client.get("/api/trips", headers=headers).json()}
    assert trip_id in mine
    demo_ids = {t["id"] for t in client.get("/api/trips").json()}
    assert trip_id not in demo_ids
