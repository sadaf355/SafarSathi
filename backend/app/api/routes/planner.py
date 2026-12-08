from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_traveler_id
from app.config import get_settings
from app.core.rate_limiting import limiter
from app.data.planner_catalog import PlanOptionError
from app.database.session import get_db
from app.schemas.planner import PlanRequest, PlannedTripOut, PlannerOptionsOut
from app.services import planner_service

router = APIRouter(prefix="/api/planner", tags=["planner"])


@router.get("/options", response_model=PlannerOptionsOut)
def planner_options(traveler_id: str = Depends(get_current_traveler_id)):
    """Destinations the planner has templates for, and the interest vocabulary."""
    return planner_service.planner_options()


@router.post("/generate", response_model=PlannedTripOut, status_code=201)
@limiter.limit(lambda: get_settings().disruption_rate_limit)
def generate_plan(
    payload: PlanRequest,
    request: Request,
    db: Session = Depends(get_db),
    traveler_id: str = Depends(get_current_traveler_id),
):
    """Builds an interest-personalized itinerary and saves it as a new trip owned
    by the caller, wired into the same dependency graph as every other trip."""
    try:
        return planner_service.create_planned_trip(db, traveler_id, payload)
    except (planner_service.UnsupportedDestinationError, PlanOptionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
