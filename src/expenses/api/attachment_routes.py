import hashlib
from typing import Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from sqlalchemy import update
from sqlalchemy.orm import Session

from expenses.ai.features import enabled_features
from expenses.ai.service import READABLE_RECEIPT_TYPES, read_receipt_in_background
from expenses.api.common import (
    _require_csrf,
    _require_current_user_id,
    _serialize_attachment,
    get_db,
    require_ai_feature,
)
from expenses.core.config import get_settings
from expenses.core.localization import translate
from expenses.db.models import ReceiptItem
from expenses.schemas.attachments import (
    ReceiptAttachmentOut,
    ReceiptAttachmentsResponseOut,
    ReceiptItemProductIn,
)
from expenses.schemas.common import StatusOut
from expenses.services.attachments import ReceiptAttachmentService
from expenses.services.transactions import TransactionService

router = APIRouter()


@router.get(
    "/api/transactions/{transaction_id:int}/attachments",
    response_model=ReceiptAttachmentsResponseOut,
)
def api_list_transaction_attachments(
    request: Request, transaction_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    try:
        TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    attachments = ReceiptAttachmentService(db, user_id=user_id).list_for_transaction(
        transaction_id
    )
    return {"attachments": [_serialize_attachment(a) for a in attachments]}


@router.post(
    "/api/transactions/{transaction_id:int}/attachments",
    response_model=ReceiptAttachmentOut,
)
def api_upload_transaction_attachment(
    transaction_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    replaces_attachment_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        TransactionService(db, user_id=user_id).get(transaction_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    service = ReceiptAttachmentService(db, user_id=user_id)
    # A replacement takes its target's slot, so it works at the attachment limit.
    replaced = None
    if replaces_attachment_id is not None:
        try:
            replaced = service.get(replaces_attachment_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if replaced.transaction_id != transaction_id:
            raise HTTPException(
                status_code=400,
                detail="Attachment belongs to another transaction",
            )
    current_count = service.count_for_transaction(transaction_id)
    if replaced is not None:
        current_count -= 1
    if current_count >= service.MAX_ATTACHMENTS_PER_TRANSACTION:
        raise HTTPException(
            status_code=400,
            detail=(
                translate(
                    "Maximum {value} attachments per transaction",
                    value=service.MAX_ATTACHMENTS_PER_TRANSACTION,
                )
            ),
        )

    original_filename = (file.filename or "").strip()
    if not original_filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    mime_type = (file.content_type or "").lower()
    if mime_type not in service.ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Unsupported attachment type")

    storage_key = service.generate_storage_key(transaction_id, original_filename)
    full_path = service.path_for_storage_key(storage_key)
    full_path.parent.mkdir(parents=True, exist_ok=True)

    max_bytes = get_settings().receipt_max_bytes
    size_bytes = 0
    digest = hashlib.sha256()
    try:
        with open(full_path, "wb") as out:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                size_bytes += len(chunk)
                if size_bytes > max_bytes:
                    full_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=400,
                        detail=translate(
                            "Attachment exceeds max size of {max_bytes} bytes",
                            max_bytes=max_bytes,
                        ),
                    )
                digest.update(chunk)
                out.write(chunk)
    finally:
        file.file.close()

    if size_bytes == 0:
        full_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Attachment is empty")

    reads_items = (
        mime_type in READABLE_RECEIPT_TYPES and "receipt_items" in enabled_features(db)
    )
    attachment = service.create_metadata(
        transaction_id=transaction_id,
        storage_key=storage_key,
        original_filename=original_filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256_hex=digest.hexdigest(),
        replaces=replaced,
        items_status="reading" if reads_items else None,
    )
    if reads_items:
        background_tasks.add_task(
            read_receipt_in_background, db.get_bind(), user_id, attachment.id
        )
    return _serialize_attachment(attachment)


@router.post(
    "/api/attachments/{attachment_id}/items/read",
    response_model=ReceiptAttachmentOut,
    dependencies=[Depends(require_ai_feature("receipt_items"))],
)
def api_read_attachment_items(
    attachment_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        attachment = ReceiptAttachmentService(db, user_id=user_id).get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if attachment.mime_type not in READABLE_RECEIPT_TYPES:
        raise HTTPException(status_code=400, detail="Only images can be read")
    if attachment.items_status == "reading":
        raise HTTPException(status_code=409, detail="The receipt is being read")
    attachment.items_status = "reading"
    attachment.items_error = None
    db.commit()
    background_tasks.add_task(
        read_receipt_in_background, db.get_bind(), user_id, attachment.id
    )
    return _serialize_attachment(attachment)


@router.put(
    "/api/attachments/{attachment_id}/items/{item_id}",
    response_model=ReceiptAttachmentOut,
)
def api_update_attachment_item(
    attachment_id: int,
    item_id: int,
    payload: ReceiptItemProductIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """Names an item's product, on this receipt and every item with its label."""
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    try:
        attachment = ReceiptAttachmentService(db, user_id=user_id).get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    item = next((item for item in attachment.items if item.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    # Label memory reads earlier items with this label, so they all take the name.
    db.execute(
        update(ReceiptItem)
        .where(ReceiptItem.user_id == user_id, ReceiptItem.label == item.label)
        .values(product=payload.product, product_named_by_user=True)
    )
    db.commit()
    db.refresh(attachment)
    for item in attachment.items:
        db.refresh(item)
    return _serialize_attachment(attachment)


@router.get(
    "/api/attachments/{attachment_id}/download",
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                "application/pdf": {},
                "image/jpeg": {},
                "image/png": {},
                "image/webp": {},
            }
        }
    },
)
def api_download_attachment(
    request: Request, attachment_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        attachment = service.get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    path = service.path_for_storage_key(attachment.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Attachment file not found")

    etag = f'"{attachment.sha256_hex}"'
    cache_control = "private, no-cache"
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": cache_control},
        )

    return FileResponse(
        path,
        media_type=attachment.mime_type,
        filename=attachment.original_filename,
        content_disposition_type="inline",
        headers={"ETag": etag, "Cache-Control": cache_control},
    )


@router.get(
    "/api/attachments/{attachment_id}/thumbnail",
    response_class=FileResponse,
    responses={200: {"content": {"image/webp": {}}}},
)
def api_attachment_thumbnail(
    request: Request, attachment_id: int, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        attachment = service.get(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        thumb_path = service.ensure_thumbnail(attachment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if thumb_path is None:
        raise HTTPException(status_code=404, detail="No thumbnail available")

    # Named after the cached file, so copies from earlier cache layouts revalidate.
    etag = f'"{thumb_path.stem}"'
    cache_control = "private, no-cache"
    if request.headers.get("if-none-match") == etag:
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": cache_control},
        )
    return FileResponse(
        thumb_path,
        media_type="image/webp",
        headers={"ETag": etag, "Cache-Control": cache_control},
    )


@router.delete("/api/attachments/{attachment_id}", response_model=StatusOut)
def api_delete_attachment(
    attachment_id: int, request: Request, db: Session = Depends(get_db)
):
    user_id = _require_current_user_id(request, db)
    _require_csrf(request, db)
    service = ReceiptAttachmentService(db, user_id=user_id)
    try:
        service.delete(attachment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "ok"}
