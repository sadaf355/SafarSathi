"""Helpers for working with a trip's stack of active disruptions.

A disruption triggered with `stack=true` while others are unresolved joins them:
propagation applies all of them together (the engines already support
simultaneous hits), and recovery works through the stack in trip order, upstream
first - each plan fixes what its own disruption broke, the others stay active,
and the trip is only "recovered" once the whole stack is resolved.
"""

from __future__ import annotations

from datetime import datetime
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.propagation_engine import PropagationEngine
from app.engines.stacked_propagation import Hit, StackedPropagation
from app.models.disruption import Disruption
from app.models.itinerary_node import ItineraryNode
from app.repositories.disruption_repository import DisruptionRepository


def recovery_order(db: Session, stack: Sequence[Disruption]) -> list[Disruption]:
    """The order a stack is recovered in: by where each disruption hits the trip,
    earliest first (ties: the one triggered first).

    Upstream first is not a style choice. A rebooking is placed after whatever
    comes before it; if an earlier disruption has not been fixed, the rebooked
    booking can land in a time the trip will never reach (a return flight
    rebooked for the day of arrival, for example). Fixing earlier damage first
    gives every later plan a real itinerary to be built on."""
    if len(stack) < 2:
        return list(stack)
    ids = {d.primary_node_id for d in stack}
    starts = {
        n.id: n.scheduled_start for n in db.scalars(select(ItineraryNode).where(ItineraryNode.id.in_(ids)))
    }
    triggered = {d.id: i for i, d in enumerate(reversed(list(stack)))}  # stack is newest-first
    return sorted(stack, key=lambda d: (starts.get(d.primary_node_id) or datetime.max, triggered[d.id]))


def current_stack(db: Session, trip_id: str) -> list[Disruption]:
    """The active stack in recovery order. The first entry is the disruption
    recovery works on now; the rest stay active in the background."""
    return recovery_order(db, DisruptionRepository(db).active_stack(trip_id))


def current_disruption(db: Session, trip_id: str) -> Disruption | None:
    stack = current_stack(db, trip_id)
    return stack[0] if stack else None


def hits_of(disruptions: Sequence[Disruption]) -> list[Hit]:
    return [Hit(d.primary_node_id, d.type.value, d.delay_minutes, d.detected_at) for d in disruptions]


def propagator_for(
    base: PropagationEngine, stack: Sequence[Disruption], reference=None
) -> StackedPropagation:
    """`stack` is in recovery order (see `current_stack`): the first entry is the
    disruption being worked on, everything after it is background. An empty or
    single-entry stack gives a plain pass-through. `reference` is (engine nodes,
    engine edges) of the trip before anything is simulated or applied."""
    return StackedPropagation(base, hits_of(list(stack)[1:]), reference)


def background_labels(stack: Sequence[Disruption]) -> list[str]:
    return [d.label for d in list(stack)[1:]]
