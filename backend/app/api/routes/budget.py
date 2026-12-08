from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_traveler_id
from app.database.session import get_db
from app.schemas.budget import BudgetApplyOut, BudgetApplyRequest, BudgetPlanOut
from app.services import budget_service, trip_service

router = APIRouter(prefix="/api/trips/{trip_id}", tags=["budget"])


@router.get("/budget", response_model=BudgetPlanOut)
def trip_budget(
    trip_id: str,
    budget: float = Query(gt=0, le=100_000_000, description="Target total budget in INR"),
    db: Session = Depends(get_db),
    traveler_id: str = Depends(get_current_traveler_id),
):
    """Compares the trip's real cost with a budget and, if over, recommends the
    least disruptive swaps/drops that close the gap. Read-only."""
    try:
        return budget_service.analyze_budget(db, trip_id, budget, traveler_id)
    except trip_service.TripNotFoundError:
        raise HTTPException(status_code=404, detail=f"Trip '{trip_id}' not found")


@router.post("/budget/apply", response_model=BudgetApplyOut)
def apply_budget_move(
    trip_id: str,
    payload: BudgetApplyRequest,
    db: Session = Depends(get_db),
    traveler_id: str = Depends(get_current_traveler_id),
):
    """Applies one saving the budget check offered (swap an activity for a cheaper
    one, or drop it). Needs `confirm: true`: a person says yes first, always."""
    try:
        return budget_service.apply_move(db, trip_id, payload, traveler_id)
    except trip_service.TripNotFoundError:
        raise HTTPException(status_code=404, detail=f"Trip '{trip_id}' not found")
    except trip_service.NodeNotFoundError:
        raise HTTPException(status_code=404, detail=f"Booking '{payload.node_id}' not found on this trip")
    except budget_service.ConfirmationRequiredError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except budget_service.ActiveDisruptionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except budget_service.MoveNotAvailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
