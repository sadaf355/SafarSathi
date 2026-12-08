"""StackedPropagation: propagation when several disruptions are active at once.

The propagation engine already supports simultaneous direct hits
(`extra_overrides`). What it cannot say is *which damage belongs to which
disruption*, and recovery needs exactly that: when the newest disruption is
recovered, the older ones are still unresolved and must neither be fixed
implicitly nor block the new plan.

This wrapper exposes the same `propagate(...)` signature as `PropagationEngine`
and returns the *own* view: the impact of the disruption being worked on, with
the background disruptions still applied (so their interaction with the new one
is real) but any node whose status is exactly what the background alone would
produce reported as healthy. The recovery engine, which only reasons about
"is anything still broken", therefore sees only what this disruption is
responsible for. Use `propagate_combined` for the true state of the trip (what
gets persisted and shown). With no background hits it is a plain pass-through,
so behaviour for a single disruption is unchanged.

Each disruption is evaluated from its own detection time, so adding a newer
one never changes how an older one is judged.

Pure: no database, no network.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Sequence

from app.engines.propagation_engine import PropagationEngine
from app.engines.types import EngineEdge, EngineNode, NodeImpact, PropagationResult


@dataclass(frozen=True)
class Hit:
    """One active disruption: a direct hit on a node."""

    node_id: str
    disruption_type: str
    delay_minutes: int | None = None
    detected_at: datetime | None = None


def _mask(full: dict[str, NodeImpact], background: dict[str, NodeImpact]) -> dict[str, NodeImpact]:
    """Report as healthy every node whose status is just what the background
    disruptions alone cause. Timing is kept (a rebooking still has to start after
    a delayed upstream arrival); only the status the recovery engine reads
    is cleared. Nodes the new disruption made worse keep their status."""
    masked: dict[str, NodeImpact] = {}
    for node_id, impact in full.items():
        base = background.get(node_id)
        if base is not None and base.status != "healthy" and impact.status == base.status:
            masked[node_id] = replace(impact, status="healthy", reason=None, caused_by=None)
        else:
            masked[node_id] = impact
    return masked


class StackedPropagation:
    """`reference` is the trip as it stands NOW, before any plan is simulated:
    (nodes, edges). The background-only baseline is computed on it, once. It must
    not be recomputed on a simulation's modified copies: a rebooked flight makes
    the old transfer time look stale, and that staleness is the PLAN's doing, not
    the background disruptions' - masking it would hide exactly what the plan
    still has to reschedule. Without a reference (unit tests, one-off calls) the
    baseline is computed on whatever nodes each call is given."""

    def __init__(
        self,
        base: PropagationEngine,
        background: Sequence[Hit] = (),
        reference: tuple[list[EngineNode], list[EngineEdge]] | None = None,
    ):
        self.base = base
        self.background = tuple(background)
        self.reference = reference
        self._baseline_cache: dict[datetime | None, dict[str, NodeImpact]] = {}

    # -- helpers ----------------------------------------------------------------

    def _overrides(
        self, node_ids: set[str], disrupted_node_id: str, extra: dict[str, tuple[str, int | None]] | None
    ) -> dict[str, tuple[str, int | None]]:
        merged = {
            hit.node_id: (hit.disruption_type, hit.delay_minutes)
            for hit in self.background
            if hit.node_id in node_ids and hit.node_id != disrupted_node_id
        }
        merged.update(extra or {})
        return merged

    def _extra_times(self, node_ids: set[str], disrupted_node_id: str) -> dict[str, datetime]:
        return {
            h.node_id: h.detected_at
            for h in self.background
            if h.detected_at is not None and h.node_id in node_ids and h.node_id != disrupted_node_id
        }

    def _baseline(self, nodes: list[EngineNode], edges: list[EngineEdge], detected_at: datetime | None) -> dict[str, NodeImpact]:
        """Impact of the background disruptions alone (see the class docstring for
        which nodes/edges it is computed on)."""
        if self.reference is not None:
            if detected_at not in self._baseline_cache:
                self._baseline_cache[detected_at] = self._compute_baseline(*self.reference, detected_at)
            return self._baseline_cache[detected_at]
        return self._compute_baseline(nodes, edges, detected_at)

    def _compute_baseline(
        self, nodes: list[EngineNode], edges: list[EngineEdge], detected_at: datetime | None
    ) -> dict[str, NodeImpact]:
        node_ids = {n.id for n in nodes}
        live = [h for h in self.background if h.node_id in node_ids]
        if not live:
            return {}
        first, rest = live[0], live[1:]
        # Each background disruption is evaluated from its own detection time.
        return self.base.propagate(
            nodes,
            edges,
            first.node_id,
            first.disruption_type,
            first.delay_minutes,
            first.detected_at or detected_at,
            extra_overrides={h.node_id: (h.disruption_type, h.delay_minutes) for h in rest} or None,
            extra_detected_at={h.node_id: h.detected_at for h in rest if h.detected_at is not None} or None,
        ).impacts

    # -- PropagationEngine-compatible API ---------------------------------------

    def propagate_combined(
        self,
        nodes: list[EngineNode],
        edges: list[EngineEdge],
        disrupted_node_id: str,
        disruption_type: str,
        delay_minutes: int | None = None,
        detected_at: datetime | None = None,
        extra_overrides: dict[str, tuple[str, int | None]] | None = None,
    ) -> PropagationResult:
        """The true state of the trip: every active disruption applied."""
        node_ids = {n.id for n in nodes}
        overrides = self._overrides(node_ids, disrupted_node_id, extra_overrides)
        return self.base.propagate(
            nodes,
            edges,
            disrupted_node_id,
            disruption_type,
            delay_minutes,
            detected_at,
            extra_overrides=overrides or None,
            extra_detected_at=self._extra_times(node_ids, disrupted_node_id) or None,
        )

    def propagate(
        self,
        nodes: list[EngineNode],
        edges: list[EngineEdge],
        disrupted_node_id: str,
        disruption_type: str,
        delay_minutes: int | None = None,
        detected_at: datetime | None = None,
        extra_overrides: dict[str, tuple[str, int | None]] | None = None,
    ) -> PropagationResult:
        """The own view (see module docstring)."""
        combined = self.propagate_combined(
            nodes, edges, disrupted_node_id, disruption_type, delay_minutes, detected_at, extra_overrides
        )
        if not self.background:
            return combined
        baseline = self._baseline(nodes, edges, detected_at)
        if not baseline:
            return combined
        return PropagationResult(impacts=_mask(combined.impacts, baseline), sequence=combined.sequence)
