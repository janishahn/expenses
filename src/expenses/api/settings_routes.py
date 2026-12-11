from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import (
    _occurred_at_iso,
    _require_csrf,
    _require_current_user_id,
    get_db,
)
from expenses.auth import (
    get_user_ingest_token,
    issue_user_ingest_token,
    revoke_user_ingest_token,
)
from expenses.core.config import get_settings
from expenses.db.models import AutoCategorizationPreference, UserIngestToken
from expenses.schemas.common import IdOut, StatusOut
from expenses.schemas.settings import (
    AutoCategorizationSettingsIn,
    AutoCategorizationSettingsOut,
    BalanceAnchorIn,
    IngestTokenCreateResponseOut,
    SettingsResponseOut,
)
from expenses.services.auto_categorization import settings_for, train_user
from expenses.services.balance_anchors import BalanceAnchorService

router = APIRouter()


def _serialize_balance_anchor(anchor) -> dict[str, object]:
    return {
        "id": anchor.id,
        "as_of_at": _occurred_at_iso(anchor.as_of_at),
        "balance_cents": anchor.balance_cents,
        "note": anchor.note,
    }


def _serialize_ingest_token_metadata(
    ingest_token: UserIngestToken,
) -> dict[str, str | None]:
    return {
        "token_hint": ingest_token.token_hint,
        "created_at": ingest_token.created_at.isoformat(),
        "updated_at": ingest_token.updated_at.isoformat(),
        "last_used_at": ingest_token.last_used_at.isoformat()
        if ingest_token.last_used_at
        else None,
    }


def _user_settings_payload(db: Session, user_id: int) -> dict[str, object]:
    settings = get_settings()
    balance_service = BalanceAnchorService(db, user_id=user_id)
    balance_anchors = balance_service.list_all()
    current_balance = balance_service.balance_as_of(
        datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)
    )
    ingest_token = get_user_ingest_token(db, user_id)
    return {
        "current_balance": current_balance,
        "auto_categorization": settings_for(db, user_id),
        "balance_anchors": [
            _serialize_balance_anchor(anchor) for anchor in balance_anchors
        ],
        "ingest_token": _serialize_ingest_token_metadata(ingest_token)
        if ingest_token
        else None,
    }


@router.get("/api/settings", response_model=SettingsResponseOut)
def api_settings(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return _user_settings_payload(db, user_id)


@router.get(
    "/api/settings/auto-categorization", response_model=AutoCategorizationSettingsOut
)
def api_auto_categorization_settings(request: Request, db: Session = Depends(get_db)):
    return settings_for(db, _require_current_user_id(request, db))


@router.put(
    "/api/settings/auto-categorization", response_model=AutoCategorizationSettingsOut
)
def api_update_auto_categorization(
    data: AutoCategorizationSettingsIn,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    preference = db.get(AutoCategorizationPreference, user_id)
    if preference is None:
        preference = AutoCategorizationPreference(user_id=user_id, enabled=False)
        db.add(preference)
    first_enable = data.enabled and not preference.enabled
    preference.enabled = data.enabled
    preference.threshold = data.threshold
    if first_enable:
        preference.training_status = "training"
    db.commit()
    if first_enable:
        background_tasks.add_task(train_user, db.get_bind(), user_id)
    return settings_for(db, user_id)


@router.post(
    "/api/settings/ingest-token",
    response_model=IngestTokenCreateResponseOut,
)
def api_create_or_rotate_user_ingest_token(
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    issued = issue_user_ingest_token(db, user_id)
    db.commit()
    return {
        "token": issued.raw_token,
        "ingest_token": _serialize_ingest_token_metadata(issued.ingest_token),
    }


@router.delete("/api/settings/ingest-token", response_model=StatusOut)
def api_delete_user_ingest_token(
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    revoke_user_ingest_token(db, user_id)
    db.commit()
    return {"status": "ok"}


@router.post("/api/settings/balance-anchors", response_model=IdOut)
def api_create_user_balance_anchor(
    data: BalanceAnchorIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    anchor = BalanceAnchorService(db, user_id=user_id).create(data)
    return {"id": anchor.id}


@router.put("/api/settings/balance-anchors/{anchor_id}", response_model=IdOut)
def api_update_user_balance_anchor(
    anchor_id: int,
    data: BalanceAnchorIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        anchor = BalanceAnchorService(db, user_id=user_id).update(anchor_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": anchor.id}


@router.delete("/api/settings/balance-anchors/{anchor_id}", response_model=StatusOut)
def api_delete_user_balance_anchor(
    anchor_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        BalanceAnchorService(db, user_id=user_id).delete(anchor_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}
