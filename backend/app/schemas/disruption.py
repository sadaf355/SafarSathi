from datetime import datetime

from pydantic import Field

from app.schemas.base import CamelModel


class DisruptionRequest(CamelModel):
    type: str
    primary_node_id: str | None = None
    # A delay is never negative, and anything past two days is a cancellation.
    delay_minutes: int | None = Field(default=None, ge=0, le=48 * 60)
    # Trigger this on top of the trip's still-active disruption(s). None (the
    # default) decides for you: stack when one is active, because a second
    # disruption that ignores the first describes a trip that does not exist.
    # Pass false to record it as a separate event (the response then warns that
    # the earlier one stays unresolved). Ignored when nothing is active.
    stack: bool | None = None


class CascadeStepOut(CamelModel):
    id: str
    description: str
    node_id: str | None = None
    timestamp: str


class DisruptionOut(CamelModel):
    id: str
    type: str
    label: str
    primary_node_id: str
    delay_minutes: int | None = None
    impact_level: str
    direct_impact: int
    downstream_impact: int
    financial_exposure: float
    refund_exposure: float
    cascade_steps: list[CascadeStepOut]
    detected_at: str
    narrative: str | None = None
    stacked: bool = False
    # Labels of the earlier, still-active disruptions this one is stacked on.
    stacked_on: list[str] = Field(default_factory=list)
    # Things the traveler should know, e.g. an earlier disruption this one was
    # deliberately NOT stacked on and which therefore stays unresolved.
    warnings: list[str] = Field(default_factory=list)


class ImpactEntryOut(CamelModel):
    node_id: str
    status: str
    reason: str | None = None
    caused_by: str | None = None
    available_buffer_minutes: int | None = None
    required_buffer_minutes: int | None = None


class PropagationResultOut(CamelModel):
    disruption: DisruptionOut
    impacts: list[ImpactEntryOut]
    sequence: list[str]
    trip_health_score: int
