"""Creates a real, persisted trip from the planner engine's output."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.data.planner_catalog import INTERESTS, TEMPLATES, PlanOptionError, Template, find_template
from app.engines.planner_engine import PlannedNode, build_plan
from app.models.booking import Booking
from app.models.dependency_edge import DependencyEdge
from app.models.enums import NodeCategory
from app.models.ids import generate_id
from app.models.itinerary_node import ItineraryNode
from app.models.trip import Trip
from app.repositories.trip_repository import TripRepository
from app.schemas.planner import PlanRequest, PlannedTripOut, PlannerDestinationOut, PlannerOptionsOut, PlannerOriginOut
from app.services import trip_service

_CATEGORY = {
    "flight": NodeCategory.FLIGHT,
    "return": NodeCategory.RETURN,
    "transfer": NodeCategory.TRANSFER,
    "hotel": NodeCategory.HOTEL,
    "activity": NodeCategory.ACTIVITY,
}
_ICON = {"flight": "plane", "return": "plane", "transfer": "car", "hotel": "hotel", "activity": "compass"}
# Hotels and activities can absorb some upstream delay; transport legs are fixed.
_FLEXIBLE = {"hotel", "activity"}
_PROVIDER = "Planner estimate"


class UnsupportedDestinationError(Exception):
    def __init__(self, destination: str):
        supported = ", ".join(t.display_name for t in TEMPLATES)
        super().__init__(f"No planner template for '{destination}' yet. Supported: {supported}.")


def planner_options() -> PlannerOptionsOut:
    return PlannerOptionsOut(
        destinations=[
            PlannerDestinationOut(
                key=t.key,
                name=t.display_name,
                origin=t.default_origin.city,
                origins=[PlannerOriginOut(city=o.city, code=o.code, default=o.default) for o in t.origins],
                length_days=t.length_days,
                min_days=max(t.min_days, t.length_days - len(t.removable_days)),
                cost_note=t.cost_note,
            )
            for t in TEMPLATES
        ],
        interests=list(INTERESTS),
    )


def _display_date(moment) -> str:
    return moment.strftime("%d %b %Y")


def _node_for(trip_id: str, node_id: str, planned: PlannedNode) -> ItineraryNode:
    return ItineraryNode(
        id=node_id,
        trip_id=trip_id,
        category=_CATEGORY[planned.category],
        label=planned.title,
        title=planned.title,
        subtitle="Suggested - not yet booked",
        location=planned.location,
        lat=planned.lat,
        lng=planned.lng,
        scheduled_start=planned.start,
        scheduled_end=planned.end,
        flexible=planned.category in _FLEXIBLE,
        provider=_PROVIDER,
        confirmation=None,
        cost=planned.cost,
        cancellation_policy="",
        refundable=False,
        day=planned.day,
        icon=_ICON[planned.category],
        description=planned.description,
        origin_code=planned.origin_code,
        destination_code=planned.destination_code,
    )


def create_planned_trip(db: Session, traveler_id: str, request: PlanRequest) -> PlannedTripOut:
    template: Template | None = find_template(request.destination)
    if template is None:
        raise UnsupportedDestinationError(request.destination)

    plan = build_plan(template, request.start_date, request.interests, request.origin, request.days)
    start = min(n.start for n in plan.nodes)
    end = max(n.end for n in plan.nodes)

    trip = Trip(
        traveler_id=traveler_id,
        name=(request.name or f"{template.display_name} trip").strip(),
        route=f"{plan.origin.city} → {template.destination}",
        origin=plan.origin.city,
        destination=template.destination,
        start_date=_display_date(start),
        end_date=_display_date(end),
        trip_value=plan.total_cost,
    )
    TripRepository(db).save(trip)

    node_ids = {n.key: generate_id("node") for n in plan.nodes}
    for planned in plan.nodes:
        node = _node_for(trip.id, node_ids[planned.key], planned)
        db.add(node)
        route = (
            f"{planned.origin_code} → {planned.destination_code}"
            if planned.origin_code and planned.destination_code
            else planned.location
        )
        db.add(
            Booking(
                trip_id=trip.id,
                node_id=node.id,
                category=node.category,
                provider=_PROVIDER,
                confirmation="",
                cost=planned.cost,
                refundable=False,
                cancellation_policy="",
                route=route,
            )
        )
    db.flush()  # nodes must exist before edges reference them

    for edge in plan.edges:
        db.add(
            DependencyEdge(
                trip_id=trip.id,
                source_id=node_ids[edge.source],
                target_id=node_ids[edge.target],
                dependency_type=edge.dependency_type,
                min_buffer_minutes=edge.min_buffer_minutes,
                risk_buffer_minutes=edge.risk_buffer_minutes,
                upstream_reference=edge.upstream_reference,
            )
        )
    db.commit()

    within = None if request.budget is None else plan.total_cost <= request.budget
    return PlannedTripOut(
        trip=trip_service.get_trip_out(db, trip.id, traveler_id),
        personalized_node_ids=[node_ids[k] for k in plan.personalized_keys],
        planning_trace=plan.trace,
        estimated_cost=plan.total_cost,
        budget=request.budget,
        within_budget=within,
        days=plan.days,
        origin=plan.origin.city,
        cost_note=template.cost_note,
    )
