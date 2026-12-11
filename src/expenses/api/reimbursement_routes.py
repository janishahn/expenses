from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import _require_csrf, _require_current_user_id, get_db
from expenses.db.models import TransactionType
from expenses.schemas.common import StatusOut
from expenses.schemas.reimbursements import (
    AllocationIDOut,
    OpenReimbursementsResponseOut,
    ReimbursementAllocationIn,
    ReimbursementExpenseSearchResponseOut,
)
from expenses.schemas.transactions import TransactionReimbursementsResponseOut
from expenses.services.reimbursements import ReimbursementService
from expenses.services.transactions import TransactionService

router = APIRouter()


@router.get(
    "/api/transactions/{transaction_id:int}/reimbursements",
    response_model=TransactionReimbursementsResponseOut,
)
def api_transaction_reimbursements(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    reimbursements = ReimbursementService(db, user_id=user_id)
    if txn.type == TransactionType.income:
        allocated_total = (
            reimbursements.allocated_total_for_reimbursement(txn.id)
            if txn.is_reimbursement
            else 0
        )
        remaining_to_allocate = (
            max(0, txn.amount_cents - allocated_total) if txn.is_reimbursement else 0
        )
        allocations = (
            reimbursements.allocations_for_reimbursement(txn.id)
            if txn.is_reimbursement
            else []
        )
        return {
            "mode": "income",
            "is_reimbursement": txn.is_reimbursement,
            "allocated_total_cents": allocated_total,
            "remaining_to_allocate_cents": remaining_to_allocate,
            "allocations_out": [
                {
                    "allocation_id": alloc.id,
                    "amount_cents": alloc.amount_cents,
                    "expense_transaction": {
                        "id": alloc.expense_transaction.id,
                        "date": alloc.expense_transaction.date.isoformat(),
                        "title": alloc.expense_transaction.title,
                        "deleted_at": alloc.expense_transaction.deleted_at.isoformat()
                        if alloc.expense_transaction.deleted_at
                        else None,
                        "category": (
                            {
                                "id": alloc.expense_transaction.category.id,
                                "name": alloc.expense_transaction.category.name,
                                "type": alloc.expense_transaction.category.type.value,
                            }
                            if alloc.expense_transaction.category
                            else None
                        ),
                    },
                }
                for alloc in allocations
            ],
        }

    reimbursed_total = reimbursements.reimbursed_total_for_expense(txn.id)
    net_cost = max(0, txn.amount_cents - reimbursed_total)
    allocations_in = reimbursements.allocations_for_expense(txn.id)
    return {
        "mode": "expense",
        "reimbursed_total_cents": reimbursed_total,
        "net_cost_cents": net_cost,
        "allocations_in": [
            {
                "allocation_id": alloc.id,
                "amount_cents": alloc.amount_cents,
                "reimbursement_transaction": {
                    "id": alloc.reimbursement_transaction.id,
                    "date": alloc.reimbursement_transaction.date.isoformat(),
                    "title": alloc.reimbursement_transaction.title,
                    "deleted_at": alloc.reimbursement_transaction.deleted_at.isoformat()
                    if alloc.reimbursement_transaction.deleted_at
                    else None,
                    "category": (
                        {
                            "id": alloc.reimbursement_transaction.category.id,
                            "name": alloc.reimbursement_transaction.category.name,
                            "type": alloc.reimbursement_transaction.category.type.value,
                        }
                        if alloc.reimbursement_transaction.category
                        else None
                    ),
                },
            }
            for alloc in allocations_in
        ],
    }


@router.get(
    "/api/transactions/{transaction_id:int}/open-reimbursements",
    response_model=OpenReimbursementsResponseOut,
)
def api_transaction_open_reimbursements(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        data = ReimbursementService(
            db, user_id=user_id
        ).open_reimbursements_for_expense(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "remaining_unreimbursed_cents": data["remaining_unreimbursed_cents"],
        "results": [
            {
                "reimbursement": {
                    "id": row["reimbursement"].id,
                    "date": row["reimbursement"].date.isoformat(),
                    "amount_cents": row["reimbursement"].amount_cents,
                    "title": row["reimbursement"].title,
                    "category": (
                        {
                            "id": row["reimbursement"].category.id,
                            "name": row["reimbursement"].category.name,
                            "type": row["reimbursement"].category.type.value,
                        }
                        if row["reimbursement"].category
                        else None
                    ),
                },
                "remaining_to_allocate_cents": row["remaining_to_allocate_cents"],
                "allocated_to_this_cents": row["allocated_to_this_cents"],
                "suggested_amount_cents": row["suggested_amount_cents"],
            }
            for row in data["results"]
        ],
    }


@router.get(
    "/api/reimbursements/{reimbursement_id}/expense-search",
    response_model=ReimbursementExpenseSearchResponseOut,
)
def api_reimbursement_expense_search(
    reimbursement_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    query = str(request.query_params.get("q") or "").strip()
    try:
        results = ReimbursementService(
            db, user_id=user_id
        ).search_expenses_for_reimbursement(reimbursement_id, query=query, limit=25)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "results": [
            {
                "expense": {
                    "id": row["expense"].id,
                    "date": row["expense"].date.isoformat(),
                    "amount_cents": row["expense"].amount_cents,
                    "title": row["expense"].title,
                    "category": (
                        {
                            "id": row["expense"].category.id,
                            "name": row["expense"].category.name,
                            "type": row["expense"].category.type.value,
                        }
                        if row["expense"].category
                        else None
                    ),
                },
                "reimbursed_total_cents": row["reimbursed_total_cents"],
                "remaining_unreimbursed_cents": row["remaining_unreimbursed_cents"],
                "allocated_to_this_cents": row["allocated_to_this_cents"],
                "suggested_amount_cents": row["suggested_amount_cents"],
            }
            for row in results
        ]
    }


@router.post(
    "/api/reimbursements/{reimbursement_id}/allocations",
    response_model=AllocationIDOut,
)
def api_upsert_reimbursement_allocation(
    reimbursement_id: int,
    data: ReimbursementAllocationIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        allocation = ReimbursementService(db, user_id=user_id).upsert_allocation(
            reimbursement_id, data.expense_transaction_id, data.amount_cents
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"allocation_id": allocation.id}


@router.delete(
    "/api/reimbursements/allocations/{allocation_id}", response_model=StatusOut
)
def api_delete_reimbursement_allocation(
    allocation_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        ReimbursementService(db, user_id=user_id).delete_allocation(allocation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}
