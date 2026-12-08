from datetime import date

from app.data.planner_catalog import LADAKH, find_template, options_for_title
from app.engines.graph_engine import GraphEngine
from app.engines.planner_engine import build_plan

START = date(2026, 6, 12)


def _titles(plan):
    return [n.title for n in plan.nodes]


def test_no_interests_keeps_every_default_activity():
    plan = build_plan(LADAKH, START, [])
    assert plan.personalized_keys == []
    assert "Alchi Monastery" in _titles(plan)
    assert plan.total_cost == sum(s.cost for s in LADAKH.resolve()[1]) == 59300


def test_adventure_interest_swaps_in_adventure_variants():
    plan = build_plan(LADAKH, START, ["Adventure"])
    titles = _titles(plan)
    assert "Pangong Lake Kayaking" in titles and "Pangong Lake" not in titles
    assert "Sham Valley Rock Climbing" in titles and "Alchi Monastery" not in titles
    assert any("swapped 'Pangong Lake'" in line for line in plan.trace)


def test_interest_matching_is_case_insensitive_and_deduplicated():
    a = build_plan(LADAKH, START, ["adventure", "ADVENTURE", " Adventure "])
    b = build_plan(LADAKH, START, ["Adventure"])
    assert _titles(a) == _titles(b)
    assert a.trace[0] == "Traveler interests: adventure"


def test_default_kept_when_it_already_matches_as_well_as_the_variant():
    # Magnetic Hill is tagged Adventure; its variant is Food. With only
    # "Adventure" selected the default must stay.
    plan = build_plan(LADAKH, START, ["Adventure"])
    assert "Magnetic Hill & Gurudwara" in _titles(plan)
    assert any("kept 'Magnetic Hill & Gurudwara'" in line for line in plan.trace)


def test_transport_and_hotels_are_never_changed_by_interests():
    base = build_plan(LADAKH, START, [])
    tuned = build_plan(LADAKH, START, ["Adventure", "Food", "Relaxed"])
    fixed = lambda p: [(n.title, n.start, n.end, n.cost) for n in p.nodes if n.category != "activity"]
    assert fixed(base) == fixed(tuned)


def test_dates_follow_the_start_date_and_nodes_are_chronological():
    plan = build_plan(LADAKH, START, [])
    assert plan.nodes[0].start.date() == START
    assert plan.nodes[-1].start.date() == date(2026, 6, 17)
    starts = [n.start for n in plan.nodes]
    assert starts == sorted(starts)
    assert all(n.end > n.start for n in plan.nodes)


def test_edges_form_a_valid_acyclic_chain_covering_every_node():
    plan = build_plan(LADAKH, START, ["Food"])
    ids = [n.key for n in plan.nodes]
    graph = GraphEngine(ids, [(e.source, e.target) for e in plan.edges])
    assert graph.validate_graph() == []
    assert len(plan.edges) == len(ids) - 1


def test_flights_are_fed_by_hard_edges_with_the_standard_buffer():
    plan = build_plan(LADAKH, START, [])
    by_key = {n.key: n for n in plan.nodes}
    for edge in plan.edges:
        target = by_key[edge.target]
        if target.category in ("flight", "return"):
            assert edge.dependency_type == "hard"
            assert (edge.min_buffer_minutes, edge.risk_buffer_minutes) == (60, 30)


def test_catalog_lookup_helpers():
    assert find_template("Leh") is LADAKH
    assert find_template("  LADAKH ") is LADAKH
    assert find_template("Atlantis") is None
    slot, others = options_for_title("Pangong Lake")
    assert slot.title == "Pangong Lake"
    assert others == [("Pangong Lake Kayaking", 1800)]
    # Works from the alternative's side too.
    _, others = options_for_title("Pangong Lake Kayaking")
    assert others == [("Pangong Lake", 1000)]
    assert options_for_title("Not in catalog") is None
