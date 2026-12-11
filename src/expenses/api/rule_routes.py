import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.ai.client import LLMDisabledError
from expenses.ai.schemas import RuleSuggestionOut
from expenses.ai.service import LLMAssistantService
from expenses.api.common import (
    _require_csrf,
    _require_current_user_id,
    get_db,
    require_ai_feature,
)
from expenses.core.safe_regex import RegexRejected, safe_regex_search
from expenses.db.models import Category, Tag, Transaction
from expenses.schemas.common import MIN_LEDGER_DATE, IdOut, StatusOut
from expenses.schemas.rules import (
    RuleIn,
    RulePreviewOut,
    RulesResponseOut,
    RuleToggleIn,
)
from expenses.services.categories import CategoryService
from expenses.services.rules import RuleService
from expenses.services.tags import TagService
from expenses.services.transactions import TransactionService

router = APIRouter()


@router.get("/api/rules", response_model=RulesResponseOut)
def api_rules(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    rules = RuleService(db, user_id=user_id).list_all()
    categories = CategoryService(db, user_id=user_id).list_all()
    tags = TagService(db, user_id=user_id).list_all()
    return {
        "rules": [
            {
                "id": rule.id,
                "name": rule.name,
                "enabled": rule.enabled,
                "priority": rule.priority,
                "match_type": rule.match_type.value,
                "match_value": rule.match_value,
                "transaction_type": rule.transaction_type.value
                if rule.transaction_type
                else None,
                "min_amount_cents": rule.min_amount_cents,
                "max_amount_cents": rule.max_amount_cents,
                "set_category_id": rule.set_category_id,
                "set_category": (
                    {
                        "id": rule.set_category.id,
                        "name": rule.set_category.name,
                        "type": rule.set_category.type.value,
                        "icon": rule.set_category.icon,
                        "color": rule.set_category.color,
                    }
                    if rule.set_category
                    else None
                ),
                "add_tags": json.loads(rule.add_tags_json)
                if rule.add_tags_json
                else [],
                "budget_exclude_tag_id": rule.budget_exclude_tag_id,
                "budget_exclude_tag": (
                    {
                        "id": rule.budget_exclude_tag.id,
                        "name": rule.budget_exclude_tag.name,
                    }
                    if rule.budget_exclude_tag
                    else None
                ),
            }
            for rule in rules
        ],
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
                "is_hidden_from_budget": tag.is_hidden_from_budget,
            }
            for tag in tags
        ],
    }


@router.post("/api/rules", response_model=IdOut)
def api_create_rule(data: RuleIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RuleService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rule.id}


@router.put("/api/rules/{rule_id}", response_model=IdOut)
def api_update_rule(
    rule_id: int, data: RuleIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule = RuleService(db, user_id=user_id).update(rule_id, data)
    except ValueError as exc:
        status_code = 404 if str(exc).endswith("not found") else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return {"id": rule.id}


@router.post("/api/rules/{rule_id}/toggle", response_model=StatusOut)
def api_toggle_rule(
    rule_id: int,
    data: RuleToggleIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RuleService(db, user_id=user_id).toggle(rule_id, data.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/api/rules/{rule_id}", response_model=StatusOut)
def api_delete_rule(rule_id: int, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        RuleService(db, user_id=user_id).delete(rule_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/rules/preview", response_model=RulePreviewOut)
def api_preview_rule(data: RuleIn, request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)

    recent = TransactionService(db, user_id=user_id).recent(limit=200)
    set_category = None
    if data.set_category_id is not None:
        set_category = db.get(Category, data.set_category_id)
        if not set_category or set_category.user_id != user_id:
            raise HTTPException(status_code=400, detail="Category not found")
        if data.transaction_type and set_category.type != data.transaction_type:
            raise HTTPException(status_code=400, detail="Category type mismatch")

    exclude_tag = None
    if data.budget_exclude_tag_id is not None:
        exclude_tag = db.get(Tag, data.budget_exclude_tag_id)
        if not exclude_tag or exclude_tag.user_id != user_id:
            raise HTTPException(status_code=400, detail="Tag not found")

    def matches(txn: Transaction) -> bool:
        if data.transaction_type and txn.type != data.transaction_type:
            return False
        if (
            data.min_amount_cents is not None
            and txn.amount_cents < data.min_amount_cents
        ):
            return False
        if (
            data.max_amount_cents is not None
            and txn.amount_cents > data.max_amount_cents
        ):
            return False
        title = (txn.title or "").strip()
        if not data.match_value:
            return False
        title_lower = title.lower()
        match_value_lower = data.match_value.lower()
        if data.match_type.value == "contains":
            return match_value_lower in title_lower
        if data.match_type.value == "equals":
            return title_lower == match_value_lower
        if data.match_type.value == "starts_with":
            return title_lower.startswith(match_value_lower)
        if data.match_type.value == "regex":
            try:
                return safe_regex_search(data.match_value, title)
            except RegexRejected:
                return False
        return False

    matches_count = 0
    sample: list[dict[str, object]] = []
    added_tags = set(data.add_tags)
    if exclude_tag:
        added_tags.add(exclude_tag.name)

    for txn in recent:
        if not matches(txn):
            continue
        matches_count += 1
        if len(sample) >= 10:
            continue
        before_category = txn.category.name if txn.category else "Uncategorized"
        after_category = before_category
        if set_category and set_category.type == txn.type:
            after_category = set_category.name
        sample.append(
            {
                "id": txn.id,
                "date": txn.date,
                "title": txn.title,
                "amount_cents": txn.amount_cents,
                "type": txn.type.value,
                "before_category": before_category,
                "after_category": after_category,
                "add_tags": sorted(added_tags),
            }
        )

    return {"matches_count": matches_count, "sample": sample}


@router.get(
    "/api/ai/rules/suggestions",
    response_model=list[RuleSuggestionOut],
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_rule_suggestions(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    return LLMAssistantService(db, user_id=user_id).pending_rule_suggestions()


@router.post(
    "/api/ai/rules/mine",
    response_model=list[RuleSuggestionOut],
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
async def api_ai_mine_rules(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    since_raw = request.query_params.get("since")
    since = None
    if since_raw:
        try:
            since = date.fromisoformat(since_raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid since date") from exc
        # An earlier date means all history; year 1 cannot convert to UTC.
        since = max(since, MIN_LEDGER_DATE)
    try:
        await LLMAssistantService(db, user_id=user_id).mine_rule_suggestions(
            since=since
        )
    except LLMDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return LLMAssistantService(db, user_id=user_id).pending_rule_suggestions()


@router.post(
    "/api/ai/rules/suggestions/{suggestion_id}/accept",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_accept_rule_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rule_id = LLMAssistantService(db, user_id=user_id).accept_rule_suggestion(
            suggestion_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rule_id}


@router.post(
    "/api/ai/rules/suggestions/{suggestion_id}/reject",
    response_model=IdOut,
    dependencies=[Depends(require_ai_feature("rule_mining"))],
)
def api_ai_reject_rule_suggestion(
    suggestion_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        rejected_id = LLMAssistantService(db, user_id=user_id).reject_rule_suggestion(
            suggestion_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": rejected_id}
