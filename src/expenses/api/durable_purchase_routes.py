from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import (
    _require_csrf,
    _require_current_user_id,
    filters_from_request,
    get_db,
)
from expenses.schemas.common import StatusOut
from expenses.schemas.durable_purchases import (
    DurablePurchaseIn,
    DurablePurchaseMutationOut,
    DurablePurchasesResponseOut,
)
from expenses.services.durable_purchases import DurablePurchaseService

router = APIRouter()


@router.post(
    "/api/transactions/{transaction_id:int}/durable",
    response_model=DurablePurchaseMutationOut,
)
def api_upsert_durable_purchase(
    transaction_id: int,
    data: DurablePurchaseIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        durable = DurablePurchaseService(db, user_id=user_id).upsert(
            transaction_id, data
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "transaction_id": durable.transaction_id,
        "expected_lifespan_days": durable.expected_lifespan_days,
        "acquired_on": durable.acquired_on.isoformat(),
        "ended_on": durable.ended_on,
    }


@router.delete(
    "/api/transactions/{transaction_id:int}/durable", response_model=StatusOut
)
def api_delete_durable_purchase(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    DurablePurchaseService(db, user_id=user_id).delete(transaction_id)
    return {"status": "ok"}


@router.get("/api/durable-purchases", response_model=DurablePurchasesResponseOut)
def api_durable_purchases(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    filters = filters_from_request(request)
    items = DurablePurchaseService(db, user_id=user_id).list_computed(
        tag_ids=filters.included_tag_ids, excluded_tag_ids=filters.excluded_tag_ids
    )
    return {"items": items}
