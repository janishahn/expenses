import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from expenses.api.common import _require_csrf, _require_current_user_id, get_db
from expenses.schemas.common import StatusOut
from expenses.schemas.templates import (
    TemplateReorderIn,
    TemplatesResponseOut,
    TransactionTemplateIn,
    TransactionTemplateOut,
)
from expenses.services.templates import TransactionTemplateService

router = APIRouter()


def _serialize_template_item(template) -> dict[str, object]:
    tags = json.loads(template.tags_json) if template.tags_json else []
    return {
        "id": template.id,
        "name": template.name,
        "type": template.type.value,
        "category_id": template.category_id,
        "category": (
            {
                "id": template.category.id,
                "name": template.category.name,
                "type": template.category.type.value,
                "icon": template.category.icon,
                "color": template.category.color,
            }
            if template.category
            else None
        ),
        "default_amount_cents": template.default_amount_cents,
        "title": template.title,
        "tags": tags,
        "sort_order": template.sort_order,
    }


@router.get("/api/templates", response_model=TemplatesResponseOut)
def api_templates(request: Request, db: Session = Depends(get_db)):
    user_id = _require_current_user_id(request, db)
    templates = TransactionTemplateService(db, user_id=user_id).list_all()
    return {"templates": [_serialize_template_item(template) for template in templates]}


@router.post("/api/templates", response_model=TransactionTemplateOut)
def api_create_template(
    data: TransactionTemplateIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        template = TransactionTemplateService(db, user_id=user_id).create(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _serialize_template_item(template)


@router.put("/api/templates/{template_id}", response_model=TransactionTemplateOut)
def api_update_template(
    template_id: int,
    data: TransactionTemplateIn,
    request: Request,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        template = TransactionTemplateService(db, user_id=user_id).update(
            template_id, data
        )
    except ValueError as exc:
        status = 404 if "not found" in str(exc).lower() else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    return _serialize_template_item(template)


@router.delete("/api/templates/{template_id}", response_model=StatusOut)
def api_delete_template(
    template_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionTemplateService(db, user_id=user_id).delete(template_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/api/templates/reorder", response_model=StatusOut)
def api_reorder_templates(
    data: TemplateReorderIn, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionTemplateService(db, user_id=user_id).reorder(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}
