"""PlannerEngine: turns a catalog template + traveler interests into a plan.

Pure functions, no database and no network - the same style as the other
engines, so it is unit-testable in isolation. Persisting the plan as a real trip
is the service layer's job (app/services/planner_service.py).

Personalization rule (carried over from the TravelPilot prototype): for each
activity slot, take the alternative that matches the most interests, and use it
instead of the default when it matches at least one interest and matches at
least as many as the default does. Everything else is kept as templated.
Transport and hotel slots are never touched, so their timings - and therefore
the dependency graph - stay valid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from app.data.planner_catalog import Alternative, Origin, Slot, Template


@dataclass
class PlannedNode:
    key: str  # stable local key, used to wire edges before DB ids exist
    category: str
    title: str
    location: str
    day: int
    start: datetime
    end: datetime
    cost: float
    description: str
    origin_code: str | None = None
    destination_code: str | None = None
    personalized: bool = False
    lat: float | None = None
    lng: float | None = None


@dataclass
class PlannedEdge:
    source: str
    target: str
    dependency_type: str  # "hard" | "soft"
    min_buffer_minutes: int
    risk_buffer_minutes: int
    upstream_reference: str = "end"


@dataclass
class Plan:
    nodes: list[PlannedNode]
    edges: list[PlannedEdge]
    trace: list[str] = field(default_factory=list)
    origin: Origin | None = None
    days: int = 0

    @property
    def total_cost(self) -> float:
        return sum(n.cost for n in self.nodes)

    @property
    def personalized_keys(self) -> list[str]:
        return [n.key for n in self.nodes if n.personalized]


def _score(tags: tuple[str, ...], interests: set[str]) -> int:
    return len({t.lower() for t in tags} & interests)


def _normalize_interests(interests: list[str]) -> list[str]:
    seen: list[str] = []
    for raw in interests:
        cleaned = raw.strip()
        if cleaned and cleaned.lower() not in {s.lower() for s in seen}:
            seen.append(cleaned)
    return seen


def _at(day_one: date, day: int, hhmm: str) -> datetime:
    hours, minutes = (int(p) for p in hhmm.split(":"))
    return datetime.combine(day_one + timedelta(days=day - 1), time(hours, minutes))


def _best_alternative(slot: Slot, interests: set[str]) -> tuple[Alternative | None, int]:
    best: Alternative | None = None
    best_score = 0
    for alt in slot.alternatives:
        score = _score(alt.tags, interests)
        if score > best_score:
            best, best_score = alt, score
    return best, best_score


def edge_rule(source: PlannedNode, target: PlannedNode) -> PlannedEdge:
    """Dependency semantics between two consecutive nodes.

    - Anything feeding a flight is a hard connection (miss it and the flight is
      gone), with the same buffer rule the seeded trips use.
    - A hotel feeding an activity only needs check-in to have *started*.
    - Every other handoff is soft: delay is absorbed until the buffer is used up.
    """
    if target.category in ("flight", "return"):
        return PlannedEdge(source.key, target.key, "hard", 60, 30)
    if source.category == "hotel" and target.category == "activity":
        return PlannedEdge(source.key, target.key, "soft", 0, 0, "start")
    if source.category in ("flight", "return"):
        return PlannedEdge(source.key, target.key, "soft", 20, 10)
    return PlannedEdge(source.key, target.key, "soft", 10, 10)


def build_plan(
    template: Template,
    start_date: date,
    interests: list[str],
    origin: str | None = None,
    days: int | None = None,
) -> Plan:
    """`origin` (city or IATA code) and `days` choose the starting city and trip
    length; both default to the template's own. Raises PlanOptionError for a choice
    the template cannot do."""
    chosen, slots = template.resolve(origin, days)
    wanted = _normalize_interests(interests)
    wanted_set = {i.lower() for i in wanted}
    trace = [
        f"Traveler interests: {', '.join(wanted)}" if wanted
        else "Traveler interests: none specified - using the default plan"
    ]

    trace.append(f"Flying from {chosen.city} for {max(s.day for s in slots)} days")
    nodes: list[PlannedNode] = []
    swapped = 0
    for index, slot in enumerate(slots):
        title, location, cost, description = slot.title, slot.location, slot.cost, slot.description
        lat, lng = slot.lat, slot.lng
        personalized = False
        if slot.category == "activity" and slot.alternatives:
            alt, alt_score = _best_alternative(slot, wanted_set)
            base_score = _score(slot.tags, wanted_set)
            if alt is not None and alt_score >= base_score:
                matched = sorted({t for t in alt.tags if t.lower() in wanted_set})
                trace.append(
                    f"Day {slot.day}: matched '{', '.join(matched)}' - swapped '{slot.title}' for '{alt.title}'"
                )
                title, location, cost, description = alt.title, alt.location, alt.cost, alt.description
                lat, lng = (alt.lat, alt.lng) if alt.lat is not None else (slot.lat, slot.lng)
                personalized = True
                swapped += 1
            else:
                trace.append(f"Day {slot.day}: kept '{slot.title}' - no stronger interest match found")
        nodes.append(
            PlannedNode(
                key=f"slot-{index}",
                category=slot.category,
                title=title,
                location=location,
                day=slot.day,
                start=_at(start_date, slot.day, slot.start),
                end=_at(start_date, slot.day, slot.end),
                cost=cost,
                description=description,
                origin_code=slot.origin_code,
                destination_code=slot.destination_code,
                personalized=personalized,
                lat=lat,
                lng=lng,
            )
        )
    trace.append(f"Personalization complete - {swapped} flexible activities tailored to the traveler")

    ordered = sorted(nodes, key=lambda n: n.start)
    edges = [edge_rule(a, b) for a, b in zip(ordered, ordered[1:])]
    return Plan(nodes=ordered, edges=edges, trace=trace, origin=chosen, days=max(s.day for s in slots))
