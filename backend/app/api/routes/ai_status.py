from fastapi import APIRouter, Depends

from app.api.deps import get_current_traveler_id
from app.config import get_settings
from app.core import llm_budget
from app.services import nugen_service

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
def ai_status(traveler_id: str = Depends(get_current_traveler_id)) -> dict:
    """Which AI engines are configured and how much of today's budget is spent.
    Never exposes keys. When the budget is spent the app keeps working on its
    built-in reasoning and says so."""
    settings = get_settings()
    snap = llm_budget.budget().snapshot(traveler_id)
    exhausted = llm_budget.budget().check(traveler_id)
    return {
        "assistantConfigured": bool(settings.anthropic_api_key),
        "nugenConfigured": nugen_service.client().configured,
        "budget": snap,
        "usingBuiltInReasoning": exhausted is not None or not (settings.anthropic_api_key or nugen_service.client().configured),
        "reason": {"daily": "daily_limit", "traveler": "traveler_limit"}.get(exhausted or "", None),
    }
