from typing import Literal

from pydantic import Field

from app.schemas.base import CamelModel
from app.schemas.trip import TripOut


class BudgetMoveOut(CamelModel):
    node_id: str
    kind: str
    title: str
    saving: float
    new_title: str | None = None
    new_cost: float | None = None
    tradeoff: str


class CategoryCostOut(CamelModel):
    category: str
    cost: float
    share: float  # 0..1 of the trip total


class BudgetPlanOut(CamelModel):
    trip_id: str
    budget: float
    total_cost: float
    gap: float
    status: str
    projected_total: float
    remaining_gap: float
    fixed_cost: float
    flexible_cost: float
    # Where the total comes from: template estimates vs the traveler's own bookings.
    estimated_cost: float
    booked_cost: float
    categories: list[CategoryCostOut]
    recommended: list[BudgetMoveOut]
    options: list[BudgetMoveOut]


class BudgetApplyRequest(CamelModel):
    node_id: str = Field(min_length=1, max_length=100)
    kind: Literal["swap", "drop"]
    new_title: str | None = Field(default=None, max_length=200)
    # Changing a booking needs a human's explicit yes, the same rule as applying a
    # recovery plan. The UI sends true only after the traveler confirms.
    confirm: bool = False


class BudgetApplyOut(CamelModel):
    trip: TripOut
    kind: str
    title: str
    new_title: str | None = None
    saving: float
    total_cost: float
