from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import _require_csrf, _require_current_user_id, get_db
from expenses.schemas.forecast import (
    ForecastResponseOut,
    ForecastScenarioIn,
    ForecastScenarioResponseOut,
)
from expenses.services.forecast import ForecastService

router = APIRouter()


@router.get("/api/forecast", response_model=ForecastResponseOut)
def api_forecast(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    horizon_raw = (request.query_params.get("horizon") or "6").strip()
    mode = (request.query_params.get("mode") or "full").strip().lower()
    try:
        horizon = int(horizon_raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid horizon value") from exc
    if horizon not in {3, 6, 12}:
        raise HTTPException(status_code=400, detail="Invalid horizon value")
    try:
        return ForecastService(db, user_id=user_id).forecast(horizon=horizon, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/forecast/scenario", response_model=ForecastScenarioResponseOut)
def api_forecast_scenario(
    data: ForecastScenarioIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    mode = (request.query_params.get("mode") or "full").strip().lower()
    try:
        return ForecastService(db, user_id=user_id).scenario(payload=data, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
