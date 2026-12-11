from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from expenses.ai.client import LLMDisabledError
from expenses.ai.schemas import TransactionSuggestionOut
from expenses.ai.service import LLMAssistantService
from expenses.api.common import (
    _int_query_param,
    _occurred_at_iso,
    _require_csrf,
    _require_current_user_id,
    _require_period_in_ledger_range,
    _serialize_attachment,
    _uncategorized_category_ids,
    filters_from_request,
    get_db,
    period_from_request,
    require_ai_feature,
)
from expenses.core.clock import local_today, utc_now
from expenses.core.localization import translate
from expenses.core.periods import Period, resolve_period
from expenses.db.models import BankStatementRow, Category, Transaction, TransactionType
from expenses.schemas.common import ErrorDetailOut, IdOut, StatusOut
from expenses.schemas.transactions import (
    BulkEditRequestIn,
    BulkEditResponseOut,
    CategorySuggestionDismissIn,
    DeletedTransactionsResponseOut,
    PermanentDeleteTransactionOut,
    TransactionDetailOut,
    TransactionIdsIn,
    TransactionIn,
    TransactionSavedOut,
    TransactionsPurgedOut,
    TransactionsResponseOut,
    TransactionsRestoredOut,
    UncategorizedTransactionsResponseOut,
)
from expenses.services.auto_categorization import suggestions_for
from expenses.services.categories import CategoryService
from expenses.services.csv_transfer import CSVService
from expenses.services.durable_purchases import DurablePurchaseService
from expenses.services.tags import TagService
from expenses.services.transactions import (
    TransactionConflict,
    TransactionFilters,
    TransactionService,
)

router = APIRouter()


def _serialize_transaction_item(txn: Transaction) -> dict[str, object]:
    return {
        "id": txn.id,
        "date": txn.date.isoformat(),
        "occurred_at": _occurred_at_iso(txn.occurred_at),
        "type": txn.type.value,
        "amount_cents": txn.amount_cents,
        "net_amount_cents": txn.net_amount_cents,
        "reimbursed_total_cents": txn.reimbursed_total_cents,
        "is_reimbursement": txn.is_reimbursement,
        "category": (
            {
                "id": txn.category.id,
                "name": txn.category.name,
                "type": txn.category.type.value,
                "icon": txn.category.icon,
                "color": txn.category.color,
            }
            if txn.category
            else None
        ),
        "title": txn.title,
        "description": txn.description,
        "latitude": float(txn.latitude) if txn.latitude is not None else None,
        "longitude": float(txn.longitude) if txn.longitude is not None else None,
        "tags": [{"id": tag.id, "name": tag.name} for tag in txn.tags],
        "has_attachments": bool(txn.attachments),
        "updated_at": txn.updated_at,
    }


def _filters_from_bulk_query(
    period_slug: str | None,
    start: str | None,
    end: str | None,
    txn_type: TransactionType | None,
    category_id: int | None,
    matched_category_ids: list[int] | None,
    tag_id: int | None,
    tag_ids: list[int],
    excluded_tag_ids: list[int],
    query: str | None,
) -> tuple[Period, TransactionFilters]:
    try:
        period = resolve_period(period_slug, start, end, today=local_today())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _require_period_in_ledger_range(period)
    return period, TransactionFilters(
        type=txn_type,
        category_id=category_id,
        matched_category_ids=matched_category_ids,
        query=query,
        tag_id=tag_id,
        tag_ids=tuple(dict.fromkeys([*([tag_id] if tag_id else []), *tag_ids])),
        excluded_tag_ids=tuple(excluded_tag_ids),
    )


def _resolve_bulk_transactions(
    payload: BulkEditRequestIn, db: Session, user_id: int
) -> tuple[list[Transaction], int]:
    max_items = 1000
    txn_service = TransactionService(db, user_id=user_id)
    lifecycle = payload.operation.lifecycle
    include_deleted = lifecycle == "restore"
    expected_category_id = payload.operation.expected_category_id

    if payload.selection.mode == "ids":
        requested_ids = [int(i) for i in payload.selection.transaction_ids]
        if len(requested_ids) > max_items:
            raise HTTPException(
                status_code=400,
                detail=translate("Maximum {max_items} ids", max_items=max_items),
            )
        stmt = (
            select(Transaction)
            .options(
                joinedload(Transaction.category),
                joinedload(Transaction.tags),
                joinedload(Transaction.attachments),
            )
            .where(
                Transaction.user_id == user_id,
                Transaction.id.in_(requested_ids),
            )
        )
        if include_deleted:
            stmt = stmt.where(Transaction.deleted_at.isnot(None))
        else:
            stmt = stmt.where(Transaction.deleted_at.is_(None))
        if expected_category_id is not None:
            stmt = stmt.where(Transaction.category_id == expected_category_id)
        transactions = db.scalars(stmt).unique().all()
        return transactions, len(requested_ids) - len(transactions)

    query = payload.selection.query
    if query is None:
        raise HTTPException(
            status_code=400, detail="Query required for query selection mode"
        )
    period, filters = _filters_from_bulk_query(
        query.period,
        query.start.isoformat() if query.start else None,
        query.end.isoformat() if query.end else None,
        query.type,
        query.category,
        query.matched_category_ids,
        query.tag,
        query.tags,
        query.exclude_tags,
        query.q,
    )
    if include_deleted:
        rows = txn_service.list_deleted_for_period(period, filters, limit=max_items + 1)
    else:
        rows = txn_service.list_for_period(period, filters, limit=max_items + 1)
    if len(rows) > max_items:
        raise HTTPException(
            status_code=400,
            detail=translate(
                "Selection exceeds maximum of {max_items} transactions",
                max_items=max_items,
            ),
        )
    if expected_category_id is not None:
        kept = [row for row in rows if row.category_id == expected_category_id]
        return kept, len(rows) - len(kept)
    return rows, 0


@router.get("/api/transactions/deleted", response_model=DeletedTransactionsResponseOut)
def api_deleted_transactions(
    request: Request,
    page: int = Query(1, ge=1),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    txn_service = TransactionService(db, user_id=user_id)
    transactions = txn_service.deleted(limit=limit, offset=(page - 1) * limit)
    return {
        "total": txn_service.count_deleted(),
        "transactions": [
            {
                "id": txn.id,
                "date": txn.date.isoformat(),
                "type": txn.type.value,
                "amount_cents": txn.amount_cents,
                "category": (
                    {
                        "id": txn.category.id,
                        "name": txn.category.name,
                        "icon": txn.category.icon,
                        "color": txn.category.color,
                    }
                    if txn.category
                    else None
                ),
                "title": txn.title,
                "description": txn.description,
                "deleted_at": txn.deleted_at.isoformat() if txn.deleted_at else None,
            }
            for txn in transactions
        ],
    }


@router.post(
    "/api/transactions/deleted/restore", response_model=TransactionsRestoredOut
)
def api_restore_deleted_transactions(
    data: TransactionIdsIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        restored = TransactionService(db, user_id=user_id).restore_many(data.ids)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"restored": restored}


@router.post("/api/transactions/deleted/purge", response_model=TransactionsPurgedOut)
def api_purge_selected_deleted_transactions(
    data: TransactionIdsIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    deleted_count, _ = TransactionService(db, user_id=user_id).permanent_delete_many(
        data.ids
    )
    return {"deleted": deleted_count}


@router.post("/api/transactions/{transaction_id:int}/restore", response_model=StatusOut)
def api_restore_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).restore(transaction_id)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete(
    "/api/transactions/{transaction_id:int}/permanent",
    response_model=PermanentDeleteTransactionOut,
)
def api_permanent_delete_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        deleted_count, deleted_attachments = TransactionService(
            db, user_id=user_id
        ).permanent_delete(transaction_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail="Deleted transaction not found"
        ) from exc
    return {
        "status": "ok",
        "attachments_count": deleted_attachments,
        "deleted_count": deleted_count,
    }


@router.get(
    "/api/transactions/{transaction_id:int}", response_model=TransactionDetailOut
)
def api_get_transaction(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    durable = DurablePurchaseService(db, user_id=user_id).for_transaction(txn.id)
    TransactionService(db, user_id=user_id).hydrate_reimbursement_totals([txn])
    bank_row = db.scalar(
        select(BankStatementRow)
        .where(
            BankStatementRow.user_id == user_id,
            BankStatementRow.matched_transaction_id == txn.id,
        )
        .order_by(BankStatementRow.id)
        .limit(1)
    )
    return {
        "id": txn.id,
        "date": txn.date.isoformat(),
        "occurred_at": _occurred_at_iso(txn.occurred_at),
        "type": txn.type.value,
        "amount_cents": txn.amount_cents,
        "net_amount_cents": txn.net_amount_cents,
        "reimbursed_total_cents": txn.reimbursed_total_cents,
        "created_at": txn.created_at,
        "updated_at": txn.updated_at,
        "bank_row": (
            {
                "id": bank_row.id,
                "account_label": bank_row.account_label,
                "booking_date": bank_row.booking_date,
            }
            if bank_row
            else None
        ),
        "category_id": txn.category_id,
        "category": (
            {
                "id": txn.category.id,
                "name": txn.category.name,
                "type": txn.category.type.value,
                "icon": txn.category.icon,
                "color": txn.category.color,
            }
            if txn.category
            else None
        ),
        # Postings of rules saved without a name were stored without a title.
        "title": txn.title if (txn.title or "").strip() else txn.category.name,
        "description": txn.description,
        "latitude": float(txn.latitude) if txn.latitude is not None else None,
        "longitude": float(txn.longitude) if txn.longitude is not None else None,
        "is_reimbursement": txn.is_reimbursement,
        "tags": sorted(tag.name for tag in (txn.tags or [])),
        "durable_purchase": (
            {
                "expected_lifespan_days": durable.expected_lifespan_days,
                "acquired_on": durable.acquired_on.isoformat(),
                "ended_on": durable.ended_on,
            }
            if durable
            else None
        ),
        "attachments": [_serialize_attachment(a) for a in txn.attachments],
    }


@router.put(
    "/api/transactions/{transaction_id:int}",
    response_model=TransactionSavedOut,
    responses={
        409: {
            "model": ErrorDetailOut,
            "description": "The transaction was changed since expected_updated_at",
        }
    },
)
def api_update_transaction(
    transaction_id: int,
    data: TransactionIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).update(transaction_id, data)
    except TransactionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": txn.id, "updated_at": txn._saved_updated_at}


@router.delete("/api/transactions/{transaction_id:int}", response_model=StatusOut)
def api_delete_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).soft_delete(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/transactions", response_model=IdOut)
def api_create_transaction(
    data: TransactionIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": txn.id}


@router.get(
    "/api/ai/transaction-suggestions",
    response_model=list[TransactionSuggestionOut],
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_transaction_suggestions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    transaction_id_raw = request.query_params.get("transaction_id")
    try:
        transaction_id = int(transaction_id_raw) if transaction_id_raw else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid transaction_id") from exc
    return LLMAssistantService(db, user_id=user_id).pending_transaction_suggestions(
        transaction_id=transaction_id
    )


@router.post(
    "/api/ai/transactions/{transaction_id:int}/triage",
    response_model=TransactionSuggestionOut | None,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
async def api_ai_triage_transaction(
    transaction_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    service = LLMAssistantService(db, user_id=user_id)
    try:
        suggestion = await service.suggest_uncategorized_transaction(transaction_id)
    except LLMDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if suggestion is None:
        return None
    return service.pending_transaction_suggestions(transaction_id=transaction_id)[0]


@router.post(
    "/api/ai/transaction-suggestions/{suggestion_id}/accept",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_accept_transaction_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = LLMAssistantService(
            db, user_id=user_id
        ).accept_transaction_suggestion(suggestion_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": transaction_id}


@router.post(
    "/api/ai/transaction-suggestions/{suggestion_id}/reject",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("transaction_triage"))],
)
def api_ai_reject_transaction_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        transaction_id = LLMAssistantService(
            db, user_id=user_id
        ).reject_transaction_suggestion(suggestion_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": transaction_id}


@router.post("/api/transactions/bulk/preview", response_model=BulkEditResponseOut)
def api_transactions_bulk_preview(
    payload: BulkEditRequestIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    transactions, skipped_count = _resolve_bulk_transactions(payload, db, user_id)
    operation = payload.operation

    counts = {
        "category_changed": 0,
        "tags_added": 0,
        "tags_removed": 0,
        "tags_replaced": 0,
        "deleted": 0,
        "restored": 0,
    }

    target_category = None
    if operation.set_category_id is not None:
        target_category = db.get(Category, operation.set_category_id)
        if not target_category or target_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")

    tag_patch = operation.tag_patch
    patch_tag_names = [
        tag.strip() for tag in (tag_patch.tags if tag_patch else []) if tag.strip()
    ]
    for txn in transactions:
        if target_category is not None:
            if txn.type != target_category.type:
                raise HTTPException(
                    status_code=400,
                    detail="Category type mismatch in selected transactions",
                )
            if txn.category_id != target_category.id:
                counts["category_changed"] += 1

        if tag_patch:
            existing_lower = {tag.name.lower() for tag in txn.tags}
            if tag_patch.mode == "add":
                counts["tags_added"] += len(
                    [
                        name
                        for name in patch_tag_names
                        if name.lower() not in existing_lower
                    ]
                )
            if tag_patch.mode == "remove":
                counts["tags_removed"] += len(
                    [name for name in patch_tag_names if name.lower() in existing_lower]
                )
            if tag_patch.mode in {"replace", "clear"}:
                next_names = (
                    {name.lower() for name in patch_tag_names}
                    if tag_patch.mode == "replace"
                    else set()
                )
                if existing_lower != next_names:
                    counts["tags_replaced"] += 1

        if operation.lifecycle == "soft_delete":
            counts["deleted"] += 1
        if operation.lifecycle == "restore":
            counts["restored"] += 1

    return {
        "resolved_count": len(transactions),
        "eligible_count": len(transactions),
        "skipped_count": skipped_count,
        "sample_ids": [txn.id for txn in transactions[:20]],
        "changes": counts,
    }


@router.post("/api/transactions/bulk/apply", response_model=BulkEditResponseOut)
def api_transactions_bulk_apply(
    payload: BulkEditRequestIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    transactions, skipped_count = _resolve_bulk_transactions(payload, db, user_id)
    operation = payload.operation

    counts = {
        "category_changed": 0,
        "tags_added": 0,
        "tags_removed": 0,
        "tags_replaced": 0,
        "deleted": 0,
        "restored": 0,
    }
    if not transactions:
        return {
            "resolved_count": 0,
            "eligible_count": 0,
            "skipped_count": skipped_count,
            "sample_ids": [],
            "changes": counts,
        }

    txn_service = TransactionService(db, user_id=user_id)
    if operation.lifecycle == "soft_delete":
        counts["deleted"] = txn_service.soft_delete_many(
            [txn.id for txn in transactions]
        )
        return {
            "resolved_count": len(transactions),
            "eligible_count": len(transactions),
            "skipped_count": skipped_count,
            "sample_ids": [txn.id for txn in transactions[:20]],
            "changes": counts,
        }
    if operation.lifecycle == "restore":
        try:
            counts["restored"] = txn_service.restore_many(
                [txn.id for txn in transactions]
            )
        except TransactionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "resolved_count": len(transactions),
            "eligible_count": len(transactions),
            "skipped_count": skipped_count,
            "sample_ids": [txn.id for txn in transactions[:20]],
            "changes": counts,
        }

    target_category = None
    if operation.set_category_id is not None:
        target_category = db.get(Category, operation.set_category_id)
        if not target_category or target_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")

    tag_patch = operation.tag_patch
    tag_service = TagService(db, user_id=user_id)
    patch_tags = []
    if tag_patch and tag_patch.mode in {"add", "replace"}:
        try:
            patch_tags = tag_service.resolve_typed(
                [name for name in tag_patch.tags if name.strip()]
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    patch_tag_name_set = (
        {tag.name.lower() for tag in patch_tags}
        if tag_patch and tag_patch.mode in {"add", "replace"}
        else {
            tag.strip().lower()
            for tag in (tag_patch.tags if tag_patch else [])
            if tag.strip()
        }
    )

    for txn in transactions:
        if target_category is not None:
            if txn.type != target_category.type:
                raise HTTPException(
                    status_code=400,
                    detail="Category type mismatch in selected transactions",
                )
            if txn.category_id != target_category.id:
                txn.category_id = target_category.id
                txn.auto_category_confidence = None
                counts["category_changed"] += 1

        if not tag_patch:
            continue
        tag_ids_before = {tag.id for tag in txn.tags}
        existing_by_lower = {tag.name.lower(): tag for tag in txn.tags}
        if tag_patch.mode == "add":
            for patch_tag in patch_tags:
                if patch_tag.name.lower() in existing_by_lower:
                    continue
                txn.tags.append(patch_tag)
                counts["tags_added"] += 1
        elif tag_patch.mode == "remove":
            before_count = len(txn.tags)
            txn.tags = [
                tag for tag in txn.tags if tag.name.lower() not in patch_tag_name_set
            ]
            counts["tags_removed"] += before_count - len(txn.tags)
        elif tag_patch.mode == "replace":
            if {tag.name.lower() for tag in txn.tags} != patch_tag_name_set:
                txn.tags = patch_tags.copy()
                counts["tags_replaced"] += 1
        elif tag_patch.mode == "clear" and txn.tags:
            txn.tags = []
            counts["tags_replaced"] += 1
        # Tag links leave the transactions row alone; stamp it for
        # expected_updated_at.
        if {tag.id for tag in txn.tags} != tag_ids_before:
            txn.updated_at = utc_now()

    db.commit()
    return {
        "resolved_count": len(transactions),
        "eligible_count": len(transactions),
        "skipped_count": skipped_count,
        "sample_ids": [txn.id for txn in transactions[:20]],
        "changes": counts,
    }


@router.get(
    "/api/transactions/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def api_export_transactions_csv(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    transactions = TransactionService(db, user_id=user_id).all_for_period(
        period, filters
    )
    csv_text = CSVService(db, user_id=user_id).export(transactions)
    filename = f"transactions_{period.start}_{period.end}.csv"
    return StreamingResponse(
        iter([csv_text]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/transactions", response_model=TransactionsResponseOut)
def api_transactions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    page = _int_query_param(request, "page", 1)
    page = max(page, 1)
    limit = _int_query_param(request, "limit", 50)
    # A printout gathers every row 1000 at a time; each page stays a few MB.
    limit = min(max(limit, 1), 1000)
    offset = (page - 1) * limit
    txn_service = TransactionService(db, user_id=user_id)
    items = txn_service.list_for_period(period, filters, limit=limit + 1, offset=offset)
    has_more = len(items) > limit
    items = items[:limit]

    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_filter_options(
        (*filters.included_tag_ids, *filters.excluded_tag_ids)
    )
    return {
        "items": [_serialize_transaction_item(txn) for txn in items],
        "page": page,
        "limit": limit,
        "has_more": has_more,
        "total": txn_service.count_for_period(period, filters),
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "type": filters.type.value if filters.type else None,
            "category_id": filters.category_id,
            "tag_id": filters.tag_id,
            "included_tag_ids": list(filters.included_tag_ids),
            "excluded_tag_ids": list(filters.excluded_tag_ids),
            "query": filters.query,
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [
            {
                "id": tag.id,
                "name": tag.name,
                "archived_at": tag.archived_at,
            }
            for tag in tags
        ],
    }


@router.get("/api/transactions/summary", include_in_schema=False)
def api_transactions_summary(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    return TransactionService(db, user_id=user_id).summary_for_period(period, filters)


@router.get(
    "/api/transactions/uncategorized",
    response_model=UncategorizedTransactionsResponseOut,
)
def api_uncategorized_transactions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    period = period_from_request(request)
    filters = filters_from_request(request)
    page = _int_query_param(request, "page", 1)
    page = max(page, 1)
    limit = _int_query_param(request, "limit", 50)
    limit = min(max(limit, 1), 100)
    offset = (page - 1) * limit

    txn_service = TransactionService(db, user_id=user_id)
    uncategorized_ids = _uncategorized_category_ids(db, user_id)

    filters.matched_category_ids = uncategorized_ids
    items = txn_service.list_for_period(
        period,
        filters,
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(items) > limit
    items = items[:limit]
    total = txn_service.count_for_period(period, filters)

    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_all()
    suggestions = suggestions_for(db, user_id, items)
    return {
        "items": [
            {
                **_serialize_transaction_item(txn),
                "suggestion": (
                    {
                        "category_id": suggestions[txn.id].category_id,
                        "confidence": suggestions[txn.id].confidence,
                    }
                    if txn.id in suggestions
                    else None
                ),
            }
            for txn in items
        ],
        "page": page,
        "limit": limit,
        "has_more": has_more,
        "total": total,
        "definition": {
            "category_name": "Uncategorized",
            "matched_category_ids": uncategorized_ids,
        },
        "period": {
            "slug": period.slug,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        },
        "filters": {
            "type": filters.type.value if filters.type else None,
            "category_id": filters.category_id,
            "tag_id": filters.tag_id,
            "included_tag_ids": list(filters.included_tag_ids),
            "excluded_tag_ids": list(filters.excluded_tag_ids),
            "query": filters.query,
        },
        "categories": [
            {
                "id": category.id,
                "name": category.name,
                "type": category.type.value,
                "icon": category.icon,
                "color": category.color,
            }
            for category in categories
        ],
        "tags": [{"id": tag.id, "name": tag.name} for tag in tags],
    }


@router.post(
    "/api/transactions/{transaction_id:int}/category-suggestion/dismiss",
    response_model=StatusOut,
)
def api_dismiss_category_suggestion(
    transaction_id: int,
    data: CategorySuggestionDismissIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        txn = TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    category = db.get(Category, data.category_id)
    if category is None or category.user_id != user_id:
        raise HTTPException(status_code=400, detail="Category not found")
    txn.category_suggestion_dismissed_id = category.id
    db.commit()
    return {"status": "ok"}
