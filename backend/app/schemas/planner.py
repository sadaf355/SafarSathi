from datetime import date

from pydantic import Field, field_validator

from app.schemas.base import CamelModel
from app.schemas.trip import TripOut


class PlanRequest(CamelModel):
    destination: str = Field(min_length=1, max_length=80)
    start_date: date
    name: str | None = Field(default=None, max_length=120)
    budget: float | None = Field(default=None, gt=0, le=100_000_000)
    interests: list[str] = Field(default_factory=list, max_length=8)
    # City or IATA code the trip starts from (default: the destination's usual one).
    origin: str | None = Field(default=None, max_length=40)
    # Trip length in days (default: the template's full length).
    days: int | None = Field(default=None, ge=1, le=30)

    @field_validator("interests")
    @classmethod
    def _clean_interests(cls, value: list[str]) -> list[str]:
        cleaned = [v.strip() for v in value if v.strip()]
        if any(len(v) > 40 for v in cleaned):
            raise ValueError("Each interest must be at most 40 characters.")
        return cleaned


class PlannedTripOut(CamelModel):
    trip: TripOut
    personalized_node_ids: list[str]
    planning_trace: list[str]
    estimated_cost: float
    budget: float | None = None
    within_budget: bool | None = None
    days: int
    origin: str
    # Where the costs come from, in words. Always an estimate, never a live price.
    cost_note: str


class PlannerOriginOut(CamelModel):
    city: str
    code: str
    default: bool


class PlannerDestinationOut(CamelModel):
    key: str
    name: str
    origin: str  # the default starting city
    origins: list[PlannerOriginOut]
    length_days: int
    min_days: int
    cost_note: str


class PlannerOptionsOut(CamelModel):
    destinations: list[PlannerDestinationOut]
    interests: list[str]
