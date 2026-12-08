from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.itinerary_engine import ItineraryEngine
from app.engines.propagation_engine import PropagationEngine
from app.engines.recovery_engine import RecoveryEngine, RecoveryPlanResult, blocks_plan
from app.models.activity import ActivityEvent
from app.models.booking import Booking
from app.models.dependency_edge import DependencyEdge
from app.models.enums import ActivityType, ChangeType, EdgeStatus, NodeStatus, NotificationCategory, NotificationSeverity, RiskLevel, TripStatus
from app.models.notification import Notification
from app.models.recovery import RecoveryAction, RecoveryPlan
from app.providers.factory import build_providers
from app.repositories.activity_repository import ActivityRepository, NotificationRepository
from app.repositories.disruption_repository import DisruptionRepository
from app.repositories.node_repository import NodeRepository
from app.repositories.recovery_repository import RecoveryRepository
from app.schemas.recovery import RecoveryChangeOut, RecoveryOptionOut, ScoreBreakdownOut
from app.schemas.trip import TripOut
from app.services import email_service, recovery_narrative
from app.services.disruption_stack import background_labels, current_disruption, current_stack, propagator_for
from app.services.converters import to_engine_edge, to_engine_node
from app.services.trip_service import get_trip, get_trip_out
from app.core.pipeline_trace import current_fault, traced
from app.providers.mock_activity_provider import MockActivityProvider
from app.providers.mock_flight_provider import MockFlightProvider
from app.providers.mock_hotel_provider import MockHotelProvider
from app.providers.mock_transfer_provider import MockTransferProvider

_propagation_engine = PropagationEngine()
_itinerary_engine = ItineraryEngine()
_providers = build_providers()  # PROVIDER_MODE decides mock vs live (see providers/factory.py)
_recovery_engine = RecoveryEngine(
    flight_provider=_providers.flight,
    hotel_provider=_providers.hotel,
    activity_provider=_providers.activity,
    transfer_provider=_providers.transfer,
)



def _recovery_engine_for(trip_id: str) -> RecoveryEngine:
    """The shared engine, except inside a Live Journey Pipeline demo run that
    asked for a provider fault on the isolated demo trip: then the project's own
    mock-provider failure mode is injected at the provider boundary."""
    fault = current_fault(trip_id)
    if not fault:
        return _recovery_engine
    return RecoveryEngine(
        flight_provider=MockFlightProvider(failure_mode=fault),
        hotel_provider=MockHotelProvider(failure_mode=fault),
        activity_provider=MockActivityProvider(failure_mode=fault),
        transfer_provider=MockTransferProvider(failure_mode=fault),
    )

class NoActiveDisruptionError(Exception):
    pass


class RecoveryPlanNotFoundError(Exception):
    pass


class RecoveryPlanUnavailableError(Exception):
    pass


class RecoveryPlanConflictError(Exception):
    """The plan can't be applied in the trip's current state (already applied,
    or it was generated for a disruption that is no longer the active one)."""


def _current_impacts(db: Session, trip_id: str):
    """Impacts of the disruption being recovered. With stacked disruptions these
    are its OWN impacts (the others still applied but not counted as this
    plan's job - see engines/stacked_propagation.py), so recovery fixes one
    disruption at a time, in trip order, without dropping or implicitly "fixing"
    the others. The caller also gets the stack so it can say so."""
    stack = current_stack(db, trip_id)
    if not stack:
        raise NoActiveDisruptionError(trip_id)
    disruption = stack[0]

    node_repo = NodeRepository(db)
    nodes = node_repo.list_for_trip(trip_id)
    edges = node_repo.list_edges_for_trip(trip_id)
    engine_nodes = [to_engine_node(n) for n in nodes]
    engine_edges = [to_engine_edge(e) for e in edges]

    result = propagator_for(_propagation_engine, stack, (engine_nodes, engine_edges)).propagate(
        nodes=engine_nodes,
        edges=engine_edges,
        disrupted_node_id=disruption.primary_node_id,
        disruption_type=disruption.type.value,
        delay_minutes=disruption.delay_minutes,
        detected_at=disruption.detected_at,
    )
    return disruption, nodes, edges, engine_nodes, engine_edges, result.impacts


def _persist_plan(db: Session, trip_id: str, disruption_id: str, plan: RecoveryPlanResult) -> RecoveryPlan:
    db_plan = RecoveryPlan(
        trip_id=trip_id,
        disruption_id=disruption_id,
        name=plan.name,
        tag=plan.tag,
        tag_color=plan.tag_color,
        description=plan.description,
        cost_delta=plan.cost_delta,
        time_impact_minutes=plan.time_impact_minutes,
        bookings_preserved=plan.bookings_preserved,
        total_bookings=plan.total_bookings,
        refund_recovered=plan.refund_recovered,
        residual_risk=RiskLevel(plan.residual_risk),
        score=plan.score,
        score_breakdown=plan.score_breakdown,
        explanation=plan.description,
        provider_reason=plan.provider_reason,
        feasible=plan.feasible,
        data_source=getattr(plan, "data_source", "simulated") or "simulated",
    )
    db.add(db_plan)
    db.flush()
    for action in plan.actions:
        db.add(
            RecoveryAction(
                recovery_plan_id=db_plan.id,
                node_id=action.node_id,
                change_type=ChangeType(action.change_type),
                description=action.description,
                new_scheduled_start=action.new_scheduled_start,
                new_scheduled_end=action.new_scheduled_end,
                new_cost=action.new_cost,
                new_provider=action.new_provider,
                new_confirmation=action.new_confirmation,
            )
        )
    db.flush()
    return db_plan


def _plan_to_out(plan: RecoveryPlan, narrative: str | None = None) -> RecoveryOptionOut:
    return RecoveryOptionOut(
        id=plan.id,
        name=plan.name,
        tag=plan.tag,
        tag_color=plan.tag_color,
        description=plan.description,
        cost_delta=plan.cost_delta,
        time_impact_minutes=plan.time_impact_minutes,
        bookings_preserved=plan.bookings_preserved,
        total_bookings=plan.total_bookings,
        refund_recovered=plan.refund_recovered,
        residual_risk=plan.residual_risk.value,
        score=plan.score,
        changes=[
            RecoveryChangeOut(
                node_id=a.node_id,
                node_label=a.node.title,
                change_type=a.change_type.value,
                description=a.description,
                new_start=a.new_scheduled_start.isoformat() if a.new_scheduled_start else None,
                new_end=a.new_scheduled_end.isoformat() if a.new_scheduled_end else None,
            )
            for a in plan.actions
        ],
        score_breakdown=ScoreBreakdownOut(
            cost=plan.score_breakdown.get("cost", 0),
            speed=plan.score_breakdown.get("speed", 0),
            preservation=plan.score_breakdown.get("preservation", 0),
            comfort=plan.score_breakdown.get("comfort", 0),
            risk=plan.score_breakdown.get("risk", 0),
        ),
        feasible=plan.feasible,
        provider_reason=plan.provider_reason or (plan.explanation if not plan.feasible else None),
        data_source=getattr(plan, "data_source", "simulated") or "simulated",
        narrative=narrative,
    )


def _stack_note(stack) -> str:
    if len(stack) < 2:
        return ""
    return f"Recovering '{stack[0].label}' first (it comes earliest in your trip); {len(stack) - 1} more stay active. "


@traced("service", "Recovery service: generate recovery options")
def generate_recovery_options(db: Session, trip_id: str, traveler_id: str | None = None) -> list[RecoveryOptionOut]:
    trip = get_trip(db, trip_id, traveler_id)
    disruption, nodes, edges, engine_nodes, engine_edges, impacts = _current_impacts(db, trip_id)

    # Clear any previous, not-yet-applied plans for this disruption before regenerating.
    existing = RecoveryRepository(db).list_for_disruption(disruption.id)
    for old_plan in existing:
        if not old_plan.applied:
            for action in list(db.scalars(select(RecoveryAction).where(RecoveryAction.recovery_plan_id == old_plan.id))):
                db.delete(action)
            db.delete(old_plan)
    db.flush()

    preferences = trip.traveler.preferences
    stack = current_stack(db, trip_id)
    engine = _recovery_engine_for(trip_id)
    if len(stack) > 1:
        # Plan against the whole stack: the older disruptions stay applied in every
        # simulation, but only what this disruption broke counts against a plan.
        engine = engine.with_propagation(propagator_for(engine.propagation, stack, (engine_nodes, engine_edges)))
    all_candidates = engine.generate_plans(
        nodes=engine_nodes,
        edges=engine_edges,
        impacts=impacts,
        disrupted_node_id=disruption.primary_node_id,
        disruption_type=disruption.type.value,
        delay_minutes=disruption.delay_minutes,
        detected_at=disruption.detected_at,
        preferences=preferences,
    )
    # Keep a single explanatory unavailable state when every candidate failed.
    # This is intentionally returned to the UI instead of collapsing to an
    # ambiguous empty array or surfacing a provider exception as a 500.
    plans = [p for p in all_candidates if p.feasible]
    if plans:
        persistable = plans
    else:
        persistable = [next((p for p in all_candidates if p.provider_reason), all_candidates[0])] if all_candidates else []

    db_plans = [_persist_plan(db, trip_id, disruption.id, p) for p in persistable]

    trip.status = TripStatus.RECOVERING
    has_feasible = bool(plans)
    ActivityRepository(db).add(
        ActivityEvent(
            trip_id=trip_id,
            type=ActivityType.RECOVERY,
            message=(f"{len(db_plans)} recovery strategies generated" if has_feasible else "No recovery options available"),
            detail=(
                _stack_note(stack) + "Ranked using your current traveler preferences."
                if has_feasible
                else (db_plans[0].description if db_plans else "No provider alternatives were available.")
            ),
        )
    )
    if has_feasible:
        NotificationRepository(db).add(
            Notification(
                trip_id=trip_id,
                severity=NotificationSeverity.MEDIUM,
                category=NotificationCategory.RECOVERY,
                title="Recovery options ready",
                message=f"{len(db_plans)} feasible recovery plan(s) were generated for your review.",
            )
        )
    db.commit()

    notes = recovery_narrative.option_notes(db_plans, preferences)
    return [_plan_to_out(p, notes.get(p.id)) for p in db_plans]


def list_recovery_options(db: Session, trip_id: str, traveler_id: str | None = None) -> list[RecoveryOptionOut]:
    """Read-only: the not-yet-applied plans already generated for the active
    disruption, best first. Unlike generate, this never deletes or recreates
    plans or writes activity/notifications - safe to call on every page load."""
    trip = get_trip(db, trip_id, traveler_id)
    disruption = current_disruption(db, trip_id)
    if disruption is None:
        return []
    plans = [p for p in RecoveryRepository(db).list_for_disruption(disruption.id) if not p.applied]
    plans.sort(key=lambda p: (not p.feasible, -p.score))
    notes = recovery_narrative.option_notes(plans, trip.traveler.preferences) if plans else {}
    return [_plan_to_out(p, notes.get(p.id)) for p in plans]


@traced("service", "Recovery service: apply chosen plan and re-validate")
def apply_recovery(
    db: Session, trip_id: str, recovery_id: str, traveler_id: str | None = None
) -> tuple[TripOut, RecoveryOptionOut, ActivityEvent, Notification]:
    trip = get_trip(db, trip_id, traveler_id)
    plan = RecoveryRepository(db).get(recovery_id)
    if plan is None or plan.trip_id != trip_id:
        raise RecoveryPlanNotFoundError(recovery_id)
    if not plan.feasible:
        raise RecoveryPlanUnavailableError(plan.explanation or plan.description)
    if plan.applied:
        raise RecoveryPlanConflictError("This recovery plan has already been applied.")

    disruption = DisruptionRepository(db).get(plan.disruption_id)
    active = current_disruption(db, trip_id)
    if disruption is None or active is None or active.id != disruption.id:
        # Applying a plan built for an earlier disruption would recompute every
        # node from that old event and silently discard the current one.
        raise RecoveryPlanConflictError(
            "This plan was generated for an earlier disruption. Generate new recovery options for the current one."
        )
    # The other disruptions in the stack stay active: they keep applying in
    # every propagation below, but only this disruption's own damage decides what
    # this plan fixed and whether it is resolved.
    stack = current_stack(db, trip_id)
    # A plan only describes the trip it was generated for. If another disruption
    # joined afterwards (it could touch the very bookings the plan reschedules),
    # applying the plan would act on a trip that no longer exists.
    joined_since = [d for d in stack if d.created_at is not None and d.created_at > plan.created_at]
    if joined_since:
        raise RecoveryPlanConflictError(
            f"This plan was generated before another disruption ({joined_since[0].label}) was added to the trip. "
            "Generate new recovery options."
        )
    node_repo = NodeRepository(db)
    nodes = node_repo.list_for_trip(trip_id)
    edges = node_repo.list_edges_for_trip(trip_id)
    node_by_id = {n.id: n for n in nodes}
    # The trip as it is before this plan changes anything: what the background
    # disruptions alone cause is measured on it, not on the post-plan itinerary.
    reference = ([to_engine_node(n) for n in nodes], [to_engine_edge(e) for e in edges])
    propagator = propagator_for(_propagation_engine, stack, reference)

    pre_impacts = propagator.propagate(
        nodes=[to_engine_node(n) for n in nodes],
        edges=[to_engine_edge(e) for e in edges],
        disrupted_node_id=disruption.primary_node_id,
        disruption_type=disruption.type.value,
        delay_minutes=disruption.delay_minutes,
        detected_at=disruption.detected_at,
    ).impacts
    # The disrupted node itself keeps its real status (e.g. still "delayed" - a
    # flight that departed late is a historical fact recovery doesn't erase);
    # only nodes further downstream flip to "recovered" once fixed.
    was_affected = {
        nid
        for nid, impact in pre_impacts.items()
        if impact.status != "healthy" and nid != disruption.primary_node_id
    }

    changed_node_ids = set()
    for action in plan.actions:
        node = node_by_id.get(action.node_id)
        if node is None:
            continue
        if action.change_type in (ChangeType.REBOOKED, ChangeType.RESCHEDULED):
            if action.new_scheduled_start:
                node.scheduled_start = action.new_scheduled_start
            if action.new_scheduled_end:
                node.scheduled_end = action.new_scheduled_end
            if action.new_cost is not None:
                node.cost = action.new_cost
            if action.new_provider:
                node.provider = action.new_provider
            if action.new_confirmation:
                node.confirmation = action.new_confirmation
            changed_node_ids.add(node.id)

            booking = db.scalars(select(Booking).where(Booking.node_id == node.id)).first()
            if booking:
                if action.new_cost is not None:
                    booking.cost = action.new_cost
                if action.new_provider:
                    booking.provider = action.new_provider
                if action.new_confirmation:
                    booking.confirmation = action.new_confirmation

    # Validate the recovered itinerary the way the recovery engine simulated it:
    # rebooked/rescheduled nodes are checked without the dependency that broke
    # them. That detachment is for this check only - the edges stay in the
    # database, so a later disruption still cascades through the whole trip.
    engine_nodes = [to_engine_node(n) for n in nodes]
    all_engine_edges = [to_engine_edge(e) for e in edges]
    engine_edges = [e for e in all_engine_edges if e.target not in changed_node_ids]
    # If the plan replaced the disrupted booking itself (a cancelled flight or
    # hotel rebooked), the disruption no longer applies to the new booking.
    primary_rebooked = disruption.primary_node_id in changed_node_ids
    propagate_args = dict(
        nodes=engine_nodes,
        edges=engine_edges,
        disrupted_node_id=disruption.primary_node_id,
        disruption_type="healthy" if primary_rebooked else disruption.type.value,
        delay_minutes=0 if primary_rebooked else disruption.delay_minutes,
        detected_at=disruption.detected_at,
    )
    # `own_impacts`: what this disruption is still responsible for (decides
    # `remaining_broken`). `impacts`: the true state of the trip, older active
    # disruptions included (what is persisted and scored). Unstacked, identical.
    own_impacts = propagator.propagate(**propagate_args).impacts
    impacts = propagator.propagate_combined(**propagate_args).impacts if len(stack) > 1 else own_impacts

    engine_by_id = {n.id: n for n in engine_nodes}
    remaining_broken = any(blocks_plan(engine_by_id[n.id], own_impacts, disruption.primary_node_id) for n in nodes)

    for node in nodes:
        impact = impacts[node.id]
        if impact.status in ("healthy", "delayed") and (node.id in was_affected or node.id in changed_node_ids):
            node.status = NodeStatus.RECOVERED
        elif node.id == disruption.primary_node_id and own_impacts[node.id].status == "broken" and not remaining_broken:
            # The missed connection marker is replaced by the rebooked leg.
            node.status = NodeStatus.RECOVERED
        else:
            node.status = NodeStatus(impact.status)
        node.status_reason = impact.reason
        node.caused_by = impact.caused_by
        node.actual_start = impact.actual_start
        node.actual_end = impact.actual_end
        booking = db.scalars(select(Booking).where(Booking.node_id == node.id)).first()
        if booking:
            booking.status = node.status

    for edge in edges:
        target_status = impacts[edge.target_id].status
        if target_status in ("healthy", "delayed") and (edge.target_id in was_affected or edge.target_id in changed_node_ids):
            target_status = "recovered"
        edge.status = (
            EdgeStatus(target_status) if target_status in EdgeStatus._value2member_map_ else EdgeStatus.AT_RISK
        )
        edge.animated = target_status == "broken"

    disruption.resolved = not remaining_broken
    plan.applied = True
    plan.applied_at = datetime.now(timezone.utc)

    # Other stacked disruptions are still active, so the trip is not recovered yet.
    still_stacked = len(stack) > 1
    trip.status = TripStatus.RECOVERED if not remaining_broken and not still_stacked else TripStatus.RECOVERING
    trip.health_score = _itinerary_engine.compute_health_score(engine_nodes, engine_edges, impacts)

    activity_event = ActivityEvent(
        trip_id=trip_id,
        type=ActivityType.RECOVERY,
        message=f"Recovery applied: {plan.name}",
        detail=f"{plan.bookings_preserved}/{plan.total_bookings} bookings preserved."
        + (
            f" Still active: {', '.join(background_labels(stack))}. Generate options for the next one."
            if still_stacked and not remaining_broken
            else ""
        ),
    )
    ActivityRepository(db).add(activity_event)
    ActivityRepository(db).add(
        ActivityEvent(trip_id=trip_id, type=ActivityType.SYSTEM, message="Itinerary recalculated", detail=None)
    )

    notification = Notification(
        trip_id=trip_id,
        severity=NotificationSeverity.LOW,
        category=NotificationCategory.RECOVERY,
        title="Recovery applied",
        message=f"Your itinerary has been recalculated. {plan.bookings_preserved}/{plan.total_bookings} "
        "commitments preserved.",
    )
    NotificationRepository(db).add(notification)

    db.commit()

    if trip.traveler is not None:
        email_service.notify_recovery_applied(
            trip.traveler.email, trip.traveler.name, trip.name, plan.name,
            plan.bookings_preserved, plan.total_bookings, plan.cost_delta,
        )

    return get_trip_out(db, trip_id), _plan_to_out(plan), activity_event, notification
