from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import _require_current_user_id, get_db
from expenses.schemas.common import MAX_LEDGER_DATE, MIN_LEDGER_DATE
from expenses.schemas.digest import DigestResponseOut
from expenses.services.digest import DigestService

router = APIRouter()


@router.get("/api/digest", response_model=DigestResponseOut)
def api_digest(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    week_of_param = (request.query_params.get("week_of") or "").strip()
    week_of: date | None = None
    if week_of_param:
        try:
            week_of = date.fromisoformat(week_of_param)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Invalid week_of value"
            ) from exc
        if not MIN_LEDGER_DATE <= week_of <= MAX_LEDGER_DATE:
            raise HTTPException(status_code=400, detail="Invalid week_of value")
    return DigestService(db, user_id=user_id).weekly_digest(week_of=week_of)
