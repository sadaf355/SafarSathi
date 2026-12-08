from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.disruption import Disruption
from app.core.pipeline_trace import traced


class DisruptionRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, disruption_id: str) -> Disruption | None:
        return self.db.get(Disruption, disruption_id)

    def list_unresolved(self, trip_id: str) -> list[Disruption]:
        """Unresolved disruptions, most recently triggered first. Ordered by
        `created_at` (trigger order), with `detected_at` only as a tiebreaker and
        for rows that predate `created_at`."""
        stmt = (
            select(Disruption)
            .where(Disruption.trip_id == trip_id, Disruption.resolved == False)  # noqa: E712
            .order_by(Disruption.created_at.desc().nulls_last(), Disruption.detected_at.desc())
        )
        return list(self.db.scalars(stmt))

    @traced("database", "Read active disruption", detail=lambda r, a, k: {"operation": "read", "table": "disruptions", "rows": int(r is not None)})
    def latest_unresolved(self, trip_id: str) -> Disruption | None:
        unresolved = self.list_unresolved(trip_id)
        return unresolved[0] if unresolved else None

    def active_stack(self, trip_id: str) -> list[Disruption]:
        """The disruptions that currently act together, newest first: the latest
        unresolved one, then each older unresolved one it was stacked on. The
        chain stops at the first disruption that was NOT stacked, so a plain
        (non-stacked) trigger still starts a fresh, independent state exactly as
        before. Empty when nothing is active."""
        unresolved = self.list_unresolved(trip_id)
        if not unresolved:
            return []
        stack = [unresolved[0]]
        for older in unresolved[1:]:
            if not stack[-1].stacked:
                break
            stack.append(older)
        return stack

    def save(self, disruption: Disruption) -> Disruption:
        self.db.add(disruption)
        self.db.flush()
        return disruption
