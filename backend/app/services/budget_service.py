"""Budget analysis for an existing trip, built on the real itinerary nodes."""

from __future__ import annotations

from sqlalchemy.orm import Session

from types import SimpleNamespace

from app.data.planner_catalog import option_details, options_for_title
from app.engines.budget_engine import BudgetItem, BudgetPlan, Move, candidate_moves, optimize
from app.engines.planner_engine import edge_rule
from app.models.booking import Booking
from app.models.dependency_edge import DependencyEdge
from app.repositories.disruption_repository import DisruptionRepository
from app.repositories.node_repository import NodeRepository
from app.schemas.budget import BudgetApplyOut, BudgetApplyRequest, BudgetMoveOut, BudgetPlanOut, CategoryCostOut
from app.services import trip_service

PLANNER_PROVIDER = "Planner estimate"  # what planner_service stamps on nodes it creates


class ConfirmationRequiredError(Exception):
    pass


class ActiveDisruptionError(Exception):
    pass


class MoveNotAvailableError(Exception):
    pass


def _item(node) -> BudgetItem:
    found = options_for_title(node.title) if node.category.value == "activity" else None
    alternatives = tuple(found[1]) if found else ()
    return BudgetItem(
        node.id, node.title, node.category.value, float(node.cost or 0), alternatives,
        estimated=(node.provider == PLANNER_PROVIDER),
    )


def _move_out(move: Move) -> BudgetMoveOut:
    return BudgetMoveOut(
        node_id=move.node_id,
        kind=move.kind,
        title=move.title,
        saving=move.saving,
        new_title=move.new_title,
        new_cost=move.new_cost,
        tradeoff=move.tradeoff,
    )


def _to_out(trip_id: str, plan: BudgetPlan) -> BudgetPlanOut:
    total = plan.total_cost or 1.0
    return BudgetPlanOut(
        trip_id=trip_id,
        budget=plan.budget,
        total_cost=plan.total_cost,
        gap=plan.gap,
        status=plan.status,
        projected_total=plan.projected_total,
        remaining_gap=plan.remaining_gap,
        fixed_cost=plan.fixed_cost,
        flexible_cost=plan.flexible_cost,
        estimated_cost=plan.estimated_cost,
        booked_cost=plan.booked_cost,
        categories=[
            CategoryCostOut(category=cat, cost=cost, share=round(cost / total, 4))
            for cat, cost in sorted(plan.category_costs.items(), key=lambda kv: -kv[1])
        ],
        recommended=[_move_out(m) for m in plan.recommended],
        options=[_move_out(m) for m in plan.options],
    )


def analyze_budget(db: Session, trip_id: str, budget: float, traveler_id: str | None = None) -> BudgetPlanOut:
    trip_service.get_trip(db, trip_id, traveler_id)  # ownership check
    nodes = NodeRepository(db).list_for_trip(trip_id)
    return _to_out(trip_id, optimize([_item(n) for n in nodes], budget))


def _bridge_edges(db: Session, trip_id: str, node, edges) -> None:
    """Before an activity is dropped, link what came before it to what came after, so
    the rest of the trip stays one connected chain (and still reacts to delays).
    A hard dependency out of the dropped node is carried over unchanged; anything
    else gets the planner's usual rule for that pair."""
    incoming = [e for e in edges if e.target_id == node.id]
    outgoing = [e for e in edges if e.source_id == node.id]
    existing = {(e.source_id, e.target_id) for e in edges}
    by_id = {n.id: n for n in NodeRepository(db).list_for_trip(trip_id)}
    for inc in incoming:
        for out in outgoing:
            pair = (inc.source_id, out.target_id)
            if pair in existing or inc.source_id == out.target_id:
                continue
            if out.dependency_type == "hard":
                attrs = dict(
                    dependency_type="hard", min_buffer_minutes=out.min_buffer_minutes,
                    risk_buffer_minutes=out.risk_buffer_minutes, upstream_reference=out.upstream_reference,
                )
            else:
                rule = edge_rule(
                    SimpleNamespace(category=by_id[inc.source_id].category.value, key=inc.source_id),
                    SimpleNamespace(category=by_id[out.target_id].category.value, key=out.target_id),
                )
                attrs = dict(
                    dependency_type=rule.dependency_type, min_buffer_minutes=rule.min_buffer_minutes,
                    risk_buffer_minutes=rule.risk_buffer_minutes, upstream_reference=rule.upstream_reference,
                )
            db.add(DependencyEdge(trip_id=trip_id, source_id=pair[0], target_id=pair[1], **attrs))
            existing.add(pair)
    db.flush()


def apply_move(db: Session, trip_id: str, request: BudgetApplyRequest, traveler_id: str) -> BudgetApplyOut:
    """Applies ONE saving the optimizer offered, after the traveler has confirmed.

    Only what `candidate_moves` offers can be applied (an activity swapped for a
    cheaper alternative in the same slot, or dropped), so this cannot be used to
    edit a booking arbitrarily. It refuses while a disruption is active: the
    itinerary is in flux and recovery owns it."""
    if not request.confirm:
        raise ConfirmationRequiredError("Changing a booking needs your explicit confirmation.")
    trip = trip_service.get_trip(db, trip_id, traveler_id)  # ownership check
    if DisruptionRepository(db).list_unresolved(trip_id):
        raise ActiveDisruptionError("Resolve the active disruption before changing the itinerary for a budget.")

    node_repo = NodeRepository(db)
    node = next((n for n in node_repo.list_for_trip(trip_id) if n.id == request.node_id), None)
    if node is None:
        raise trip_service.NodeNotFoundError(request.node_id)

    allowed = [m for m in candidate_moves(_item(node)) if m.kind == request.kind and (m.kind == "drop" or m.new_title == request.new_title)]
    if not allowed:
        raise MoveNotAvailableError(f"That is not an available saving for '{node.title}'.")
    move = allowed[0]

    old_title = node.title
    if move.kind == "swap":
        details = option_details(move.new_title)
        if details is None:  # cannot happen for an offered move, but never half-apply
            raise MoveNotAvailableError(f"No details for '{move.new_title}'.")
        trip.trip_value = max(0.0, trip.trip_value - node.cost + details.cost)
        node.title = node.label = details.title
        node.location = details.location
        node.description = details.description
        if details.lat is not None:
            node.lat, node.lng = details.lat, details.lng
        node.cost = details.cost
        booking = db.query(Booking).filter(Booking.node_id == node.id).first()
        if booking is not None:
            booking.cost = details.cost
            booking.route = details.location
        db.commit()
    else:
        _bridge_edges(db, trip_id, node, node_repo.list_edges_for_trip(trip_id))
        db.commit()
        trip_service.delete_node(db, trip_id, node.id, traveler_id)

    trip_out = trip_service.get_trip_out(db, trip_id, traveler_id)
    return BudgetApplyOut(
        trip=trip_out, kind=move.kind, title=old_title, new_title=move.new_title, saving=move.saving,
        total_cost=round(sum(float(n.cost or 0) for n in node_repo.list_for_trip(trip_id)), 2),
    )
