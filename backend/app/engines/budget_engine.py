"""BudgetEngine: finds real savings in a trip, from the trip's own numbers.

Unlike a canned list of suggestions, every option here is derived from an
actual itinerary node:
  * swap  - replace an activity with a cheaper alternative that fills the same
            slot (alternatives come from the planner catalog);
  * drop  - remove an optional activity entirely.
Flights, transfers and hotels offer no options (the data has no cheaper
substitute for them), so they are reported as fixed cost rather than invented
savings. Recommendations are chosen greedily by least "pain" per rupee saved
until the gap to budget is closed, one move per node.

Pure functions: no database, no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# How disruptive a move is to the trip: a swap keeps the slot filled, a drop
# empties it. Only used to order moves, never shown as a measured quantity.
_PAIN = {"swap": 1.0, "drop": 3.0}
_OPTIONAL_CATEGORIES = {"activity"}


@dataclass(frozen=True)
class BudgetItem:
    node_id: str
    title: str
    category: str
    cost: float
    alternatives: tuple[tuple[str, float], ...] = ()  # (title, cost) of other ways to fill the slot
    estimated: bool = False  # the cost is a template estimate, not a booked price


@dataclass(frozen=True)
class Move:
    node_id: str
    kind: str  # "swap" | "drop"
    title: str  # the node the move applies to
    saving: float
    new_title: str | None = None
    new_cost: float | None = None
    tradeoff: str = ""


@dataclass
class BudgetPlan:
    budget: float
    total_cost: float
    gap: float  # > 0 means over budget
    status: str  # "within_budget" | "fixable" | "unachievable"
    projected_total: float
    remaining_gap: float
    fixed_cost: float
    flexible_cost: float
    estimated_cost: float = 0.0  # part of the total that is template estimates
    booked_cost: float = 0.0  # part that comes from the traveler's own bookings
    category_costs: dict[str, float] = field(default_factory=dict)
    recommended: list[Move] = field(default_factory=list)
    options: list[Move] = field(default_factory=list)


def candidate_moves(item: BudgetItem) -> list[Move]:
    moves: list[Move] = []
    for new_title, new_cost in item.alternatives:
        saving = item.cost - new_cost
        if saving > 0:
            moves.append(
                Move(item.node_id, "swap", item.title, saving, new_title, new_cost,
                     f"Replaces '{item.title}' with '{new_title}' in the same time slot.")
            )
    if item.category in _OPTIONAL_CATEGORIES and item.cost > 0:
        moves.append(
            Move(item.node_id, "drop", item.title, item.cost, None, None,
                 f"Removes '{item.title}' from the itinerary; the slot is left free.")
        )
    return moves


def _priority(move: Move) -> tuple[float, float]:
    return (_PAIN[move.kind] / move.saving, -move.saving)


def optimize(items: list[BudgetItem], budget: float) -> BudgetPlan:
    total = round(sum(i.cost for i in items), 2)
    gap = round(total - budget, 2)

    category_costs: dict[str, float] = {}
    for item in items:
        category_costs[item.category] = round(category_costs.get(item.category, 0.0) + item.cost, 2)
    flexible = round(sum(c for cat, c in category_costs.items() if cat in _OPTIONAL_CATEGORIES), 2)
    fixed = round(total - flexible, 2)

    options = sorted((m for i in items for m in candidate_moves(i)), key=_priority)

    recommended: list[Move] = []
    if gap > 0:
        used: set[str] = set()
        saved = 0.0
        for move in options:
            if saved >= gap:
                break
            if move.node_id in used:
                continue
            recommended.append(move)
            used.add(move.node_id)
            saved += move.saving

    projected = round(total - sum(m.saving for m in recommended), 2)
    remaining = round(max(projected - budget, 0.0), 2)
    if gap <= 0:
        status = "within_budget"
    elif remaining == 0:
        status = "fixable"
    else:
        status = "unachievable"

    return BudgetPlan(
        budget=budget,
        total_cost=total,
        gap=gap,
        status=status,
        projected_total=projected,
        remaining_gap=remaining,
        fixed_cost=fixed,
        flexible_cost=flexible,
        estimated_cost=round(sum(i.cost for i in items if i.estimated), 2),
        booked_cost=round(sum(i.cost for i in items if not i.estimated), 2),
        category_costs=category_costs,
        recommended=recommended,
        options=options,
    )
