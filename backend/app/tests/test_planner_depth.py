"""Planner depth: data-file templates, several destinations, a chosen origin and
trip length, coordinates, and the guarantees every template must keep."""

import json
from datetime import date

import pytest

from app.data import planner_catalog as catalog
from app.data.planner_catalog import PlanOptionError, TEMPLATES, find_template, load_template
from app.engines.graph_engine import GraphEngine
from app.engines.planner_engine import build_plan

START = date(2026, 6, 12)
KEYS = [t.key for t in TEMPLATES]
INDIA = (6.0, 37.0, 68.0, 98.0)  # lat_min, lat_max, lng_min, lng_max: catches a typo'd coordinate


def combos(template):
    shortest = max(template.min_days, template.length_days - len(template.removable_days))
    for origin in template.origins:
        for days in range(shortest, template.length_days + 1):
            yield origin.code, days


# --- the templates themselves -----------------------------------------------------


def test_the_four_destinations_are_present_and_findable_by_alias():
    assert sorted(KEYS) == ["goa", "kerala", "ladakh", "rajasthan"]
    assert find_template("Munnar").key == "kerala"
    assert find_template(" Udaipur ").key == "rajasthan"
    assert find_template("north goa").key == "goa"
    assert find_template("Atlantis") is None


@pytest.mark.parametrize("key", KEYS)
def test_every_template_has_coordinates_inside_india(key):
    template = find_template(key)
    lat0, lat1, lng0, lng1 = INDIA
    for slot in template.slots:
        assert slot.lat is not None and slot.lng is not None, f"{key}: {slot.title or slot.role} has no coordinates"
        assert lat0 <= slot.lat <= lat1 and lng0 <= slot.lng <= lng1, f"{key}: {slot.title or slot.role} is outside India"
        for alt in slot.alternatives:
            if alt.lat is not None:
                assert lat0 <= alt.lat <= lat1 and lng0 <= alt.lng <= lng1, f"{key}: {alt.title}"


@pytest.mark.parametrize("key", KEYS)
def test_every_template_says_where_its_costs_come_from(key):
    note = find_template(key).cost_note.lower()
    assert "estimate" in note and "not live prices" in note and "booking" in note


@pytest.mark.parametrize("key", KEYS)
def test_every_activity_alternative_is_a_genuinely_different_activity(key):
    for slot in find_template(key).slots:
        titles = [slot.title] + [a.title for a in slot.alternatives]
        assert len(titles) == len(set(titles)), f"{key}: duplicate option under {slot.title}"
        for alt in slot.alternatives:
            assert alt.tags, f"{key}: {alt.title} has no interest tags, so it can never be chosen"


# --- origin and trip length ---------------------------------------------------------


def test_the_origin_decides_the_flights_and_their_prices():
    goa = find_template("goa")
    mumbai = build_plan(goa, START, [], origin="Mumbai")
    delhi = build_plan(goa, START, [], origin="del")  # IATA code, any case
    out = lambda p: next(n for n in p.nodes if n.category == "flight")
    back = lambda p: next(n for n in p.nodes if n.category == "return")
    assert (out(mumbai).title, out(mumbai).origin_code, out(mumbai).destination_code, out(mumbai).cost) == ("Mumbai → Goa", "BOM", "GOI", 4200)
    assert (out(delhi).title, out(delhi).origin_code, out(delhi).cost) == ("Delhi → Goa", "DEL", 6200)
    assert (back(delhi).title, back(delhi).origin_code, back(delhi).destination_code) == ("Goa → Delhi", "GOI", "DEL")
    assert delhi.total_cost - mumbai.total_cost == 4000  # only the two flights differ


def test_an_open_jaw_trip_returns_from_a_different_city_than_it_arrives_in():
    plan = build_plan(find_template("rajasthan"), START, [], origin="Mumbai")
    out = next(n for n in plan.nodes if n.category == "flight")
    back = next(n for n in plan.nodes if n.category == "return")
    assert (out.origin_code, out.destination_code) == ("BOM", "JAI")
    assert (back.origin_code, back.destination_code) == ("UDR", "BOM")
    assert back.title == "Udaipur → Mumbai"


def test_the_default_origin_is_used_when_none_is_given():
    assert build_plan(find_template("kerala"), START, []).origin.city == "Bengaluru"
    assert build_plan(find_template("ladakh"), START, []).origin.city == "Delhi"


def test_an_unsupported_origin_lists_the_supported_ones():
    with pytest.raises(PlanOptionError, match="Mumbai, Delhi, Bengaluru"):
        build_plan(find_template("goa"), START, [], origin="Atlantis")


def test_a_shorter_trip_drops_the_declared_days_and_renumbers_the_rest():
    goa = find_template("goa")
    full = build_plan(goa, START, [], days=4)
    short = build_plan(goa, START, [], days=3)
    assert full.days == 4 and short.days == 3
    assert "Dudhsagar Falls & Spice Plantation" in [n.title for n in full.nodes]
    assert "Dudhsagar Falls & Spice Plantation" not in [n.title for n in short.nodes]
    assert short.nodes[-1].day == 3 and short.nodes[-1].category == "return"
    assert short.nodes[-1].start.date() == date(2026, 6, 14)
    assert full.total_cost - short.total_cost == 2200 + 1800  # the dropped day's drive and activity


@pytest.mark.parametrize("key,days", [("goa", 2), ("goa", 5), ("ladakh", 4), ("rajasthan", 3), ("kerala", 9)])
def test_a_trip_length_the_template_cannot_do_is_refused_clearly(key, days):
    with pytest.raises(PlanOptionError, match="days"):
        build_plan(find_template(key), START, [], days=days)


@pytest.mark.parametrize("key", KEYS)
def test_every_origin_and_length_gives_a_valid_ordered_trip(key):
    """The guarantee that matters: whatever combination is allowed, the result is a
    connected, acyclic, chronological chain with the flights at each end."""
    template = find_template(key)
    for origin, days in combos(template):
        plan = build_plan(template, START, ["Food"], origin=origin, days=days)
        ids = [n.key for n in plan.nodes]
        assert GraphEngine(ids, [(e.source, e.target) for e in plan.edges]).validate_graph() == [], (origin, days)
        assert len(plan.edges) == len(ids) - 1
        starts = [n.start for n in plan.nodes]
        assert starts == sorted(starts) and all(n.end > n.start for n in plan.nodes), (origin, days)
        assert plan.nodes[0].category == "flight" and plan.nodes[-1].category == "return"
        assert {n.day for n in plan.nodes} == set(range(1, days + 1)), (origin, days)
        for edge in plan.edges:  # only a flight is ever fed by a hard edge
            target = next(n for n in plan.nodes if n.key == edge.target)
            assert (edge.dependency_type == "hard") == (target.category in ("flight", "return"))


@pytest.mark.parametrize("key", KEYS)
def test_interests_personalize_every_destination(key):
    plan = build_plan(find_template(key), START, ["Food", "Adventure"])
    assert plan.personalized_keys, f"{key}: no activity matched Food or Adventure"
    assert all(line for line in plan.trace)


@pytest.mark.parametrize("key", KEYS)
def test_planned_nodes_carry_coordinates(key):
    plan = build_plan(find_template(key), START, ["Adventure"])
    assert all(n.lat is not None and n.lng is not None for n in plan.nodes)


# --- the files are validated at load time --------------------------------------------


def _write(tmp_path, mutate):
    data = json.loads((catalog.TEMPLATE_DIR / "goa.json").read_text(encoding="utf-8"))
    mutate(data)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_a_valid_file_loads(tmp_path):
    assert load_template(_write(tmp_path, lambda d: None)).key == "goa"


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda d: d["slots"].pop(0), "outbound then one return"),
        (lambda d: d.__setitem__("origins", []), "no origins"),
        (lambda d: d["slots"][2].__setitem__("day", 9), "contiguous"),
        (lambda d: d.__setitem__("removable_days", [1]), "middle days"),
        (lambda d: d.__setitem__("min_days", 99), "min_days"),
        (lambda d: d["slots"][1].__setitem__("category", "teleport"), "unknown category"),
        (lambda d: d["slots"][1].__setitem__("end", "00:01"), "starts at or after it ends"),
    ],
)
def test_a_malformed_template_fails_loudly_at_load_time(tmp_path, mutate, message):
    with pytest.raises(ValueError, match=message):
        load_template(_write(tmp_path, mutate))


# --- through the API ----------------------------------------------------------------


def _post(client, **body):
    payload = {"destination": "Goa", "startDate": "2026-06-12", "interests": []}
    payload.update(body)
    return client.post("/api/planner/generate", json=payload)


@pytest.mark.parametrize("destination,route,days", [("Goa", "Mumbai → Goa", 4), ("Kerala", "Bengaluru → Kochi", 5), ("Rajasthan", "Delhi → Jaipur", 6), ("Ladakh", "Delhi → Leh", 6)])
def test_each_destination_plans_a_real_trip(client, destination, route, days):
    resp = _post(client, destination=destination)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["trip"]["route"] == route and body["days"] == days
    assert body["costNote"] and "estimate" in body["costNote"].lower()
    assert client.get(f"/api/trips/{body['trip']['id']}/graph").status_code == 200


def test_origin_and_length_are_honoured_end_to_end(client):
    body = _post(client, origin="Delhi", days=3).json()
    assert body["trip"]["route"] == "Delhi → Goa" and body["origin"] == "Delhi" and body["days"] == 3
    titles = [n["title"] for n in body["trip"]["nodes"]]
    assert "Delhi → Goa" in titles and "Goa → Delhi" in titles
    assert "Dudhsagar Falls & Spice Plantation" not in titles
    assert body["trip"]["startDate"] == "12 Jun 2026" and body["trip"]["endDate"] == "14 Jun 2026"


def test_planned_nodes_reach_the_map_with_coordinates(client):
    nodes = _post(client, destination="Kerala").json()["trip"]["nodes"]
    assert all(n.get("lat") is not None and n.get("lng") is not None for n in nodes)
    munnar = next(n for n in nodes if n["title"] == "Tea Gardens & Tea Museum")
    assert 9.5 < munnar["lat"] < 10.5 and 76.5 < munnar["lng"] < 77.5


def test_a_bad_origin_or_length_is_a_clear_400(client):
    bad_origin = _post(client, origin="Atlantis")
    assert bad_origin.status_code == 400 and "Mumbai" in bad_origin.json()["detail"]
    bad_days = _post(client, days=9)
    assert bad_days.status_code == 400 and "days" in bad_days.json()["detail"]
    assert _post(client, days=0).status_code == 422


def test_a_planned_goa_trip_can_be_disrupted_and_budgeted_like_any_other(client):
    trip_id = _post(client, interests=["Adventure"]).json()["trip"]["id"]
    flight = next(n for n in client.get(f"/api/trips/{trip_id}").json()["nodes"] if n["category"] == "flight")
    resp = client.post(f"/api/trips/{trip_id}/disruptions", json={"type": "flight-delay", "primaryNodeId": flight["id"], "delayMinutes": 120})
    assert resp.status_code == 200
    assert client.get(f"/api/trips/{trip_id}/budget", params={"budget": 12000}).status_code == 200
