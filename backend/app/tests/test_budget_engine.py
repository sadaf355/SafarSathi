from app.engines.budget_engine import BudgetItem, candidate_moves, optimize


def _items():
    return [
        BudgetItem("f1", "Flight", "flight", 8000),
        BudgetItem("h1", "Hotel", "hotel", 5000),
        BudgetItem("a1", "Kayaking", "activity", 1800, (("Lake Walk", 1000),)),
        BudgetItem("a2", "Museum", "activity", 600),
        BudgetItem("a3", "Free walk", "activity", 0),
    ]


def test_within_budget_recommends_nothing():
    plan = optimize(_items(), budget=20000)
    assert plan.status == "within_budget"
    assert plan.gap < 0
    assert plan.recommended == []
    assert plan.projected_total == plan.total_cost == 15400


def test_over_budget_picks_least_painful_moves_until_gap_is_closed():
    plan = optimize(_items(), budget=14800)  # gap 600
    assert plan.status == "fixable"
    assert plan.gap == 600
    # The 800 swap (pain 1) beats dropping the museum (pain 3) on pain per rupee.
    assert [(m.kind, m.node_id) for m in plan.recommended] == [("swap", "a1")]
    assert plan.projected_total == 14600
    assert plan.remaining_gap == 0


def test_one_move_per_node():
    plan = optimize(_items(), budget=14000)
    ids = [m.node_id for m in plan.recommended]
    assert len(ids) == len(set(ids))


def test_unachievable_when_only_fixed_costs_remain():
    plan = optimize(_items(), budget=5000)
    assert plan.status == "unachievable"
    assert plan.remaining_gap > 0
    # Everything that can move has moved; flights and hotels are never touched.
    assert {m.node_id for m in plan.recommended} <= {"a1", "a2"}


def test_fixed_vs_flexible_split_and_category_totals():
    plan = optimize(_items(), budget=1)
    assert plan.fixed_cost == 13000
    assert plan.flexible_cost == 2400
    assert plan.category_costs == {"flight": 8000, "hotel": 5000, "activity": 2400}


def test_free_and_transport_items_offer_no_moves():
    assert candidate_moves(BudgetItem("a3", "Free walk", "activity", 0)) == []
    assert candidate_moves(BudgetItem("f1", "Flight", "flight", 8000)) == []


def test_more_expensive_alternatives_are_not_savings():
    item = BudgetItem("a", "Walk", "activity", 300, (("Dinner", 1100),))
    kinds = [m.kind for m in candidate_moves(item)]
    assert kinds == ["drop"]


def test_options_are_sorted_best_first_and_empty_trip_is_safe():
    plan = optimize(_items(), budget=14800)
    pains = [m.saving for m in plan.options]
    assert plan.options[0].kind == "swap"
    assert len(pains) == 3  # swap kayak, drop kayak, drop museum
    empty = optimize([], budget=100)
    assert empty.total_cost == 0 and empty.status == "within_budget"
