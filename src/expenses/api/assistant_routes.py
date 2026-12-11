"""The Assistant's chats and streamed turns."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from functools import partial
from typing import Annotated

from anyio import from_thread
from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from expenses.ai.assistant import (
    AssistantCapabilitiesOut,
    AssistantChatOut,
    AssistantChatSummaryOut,
    AssistantConflictError,
    AssistantDecisionIn,
    AssistantMessageIn,
    AssistantModel,
    AssistantNotFoundError,
    AssistantService,
    AssistantSettingsIn,
    AssistantSettingsOut,
    TurnRequest,
    follow_turn,
    stop_turn,
    stream_turn,
)
from expenses.ai.assistant_tools import AssistantClient
from expenses.ai.backends import build_model, reads_images
from expenses.ai.client import LLMDisabledError, model_settings
from expenses.ai.features import ResolvedFeature, resolve
from expenses.ai.service import model_image
from expenses.api.ai_routes import no_store
from expenses.api.common import (
    _require_csrf,
    _require_current_user_id,
    get_db,
    require_ai_feature,
)
from expenses.auth.dependencies import _parse_bearer_token
from expenses.db.session import SessionLocal

router = APIRouter(
    prefix="/api/assistant",
    dependencies=[Depends(require_ai_feature("spending_chat")), Depends(no_store)],
)


def _resolved(db: Session) -> ResolvedFeature:
    try:
        return resolve(db, "spending_chat")
    except LLMDisabledError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def get_assistant_model(
    request: Request, db: Session = Depends(get_db)
) -> AssistantModel:
    # Checked before the model lookup, which may call the AI backend.
    _require_current_user_id(request, db)
    _require_csrf(request, db)
    resolved = _resolved(db)
    return AssistantModel(
        model=build_model(resolved.backend, resolved.model),
        settings=model_settings(resolved, cache=True),
        backend=resolved.backend.name,
        llm_provider=resolved.backend.kind,
        reads_images=reads_images(resolved.backend, resolved.model),
    )


def get_stream_session_factory() -> Callable[[], Session]:
    return SessionLocal


def _client(request: Request) -> AssistantClient:
    # The iOS app signs in with a bearer token; the web app uses a session cookie.
    return "ios" if _parse_bearer_token(request) else "web"


def _service(request: Request, db: Session) -> AssistantService:
    return AssistantService(db, user_id=_require_current_user_id(request, db))


def _stream(lines: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(
        lines,
        media_type="application/x-ndjson",
        # GZipMiddleware's deflate buffer withholds every NDJSON line until the
        # response closes. Marking the body as already encoded streams each line.
        headers={"Cache-Control": "no-cache", "Content-Encoding": "identity"},
    )


def _start(
    request: Request,
    turn: TurnRequest,
    model: AssistantModel,
    session_factory: Callable[[], Session],
) -> StreamingResponse:
    # The turn starts on the event loop before the response, so it runs even when
    # the client is gone before the first line.
    try:
        lines = from_thread.run_sync(
            partial(
                stream_turn,
                turn,
                model=model,
                session_factory=session_factory,
                client=_client(request),
            )
        )
    except AssistantConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _stream(lines)


@router.get("/settings", response_model=AssistantSettingsOut)
def settings(request: Request, db: Session = Depends(get_db)):
    return _service(request, db).settings()


@router.put("/settings", response_model=AssistantSettingsOut)
def update_settings(
    data: AssistantSettingsIn, request: Request, db: Session = Depends(get_db)
):
    service = _service(request, db)
    _require_csrf(request, db)
    return service.update_settings(data)


@router.get("/capabilities", response_model=AssistantCapabilitiesOut)
def capabilities(request: Request, db: Session = Depends(get_db)):
    _require_current_user_id(request, db)
    resolved = _resolved(db)
    return AssistantCapabilitiesOut(
        images=reads_images(resolved.backend, resolved.model) is not False
    )


@router.get("/chats", response_model=list[AssistantChatSummaryOut])
def chats(request: Request, db: Session = Depends(get_db)):
    return _service(request, db).chats()


@router.get("/chats/{chat_id}", response_model=AssistantChatOut)
def chat(chat_id: str, request: Request, db: Session = Depends(get_db)):
    try:
        return _service(request, db).chat_out(chat_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str, request: Request, db: Session = Depends(get_db)):
    service = _service(request, db)
    _require_csrf(request, db)
    try:
        service.delete_chat(chat_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from_thread.run_sync(stop_turn, chat_id)
    return Response(status_code=204)


@router.get(
    "/chats/{chat_id}/stream",
    response_class=StreamingResponse,
    responses={204: {"description": "No turn is running in the chat."}},
)
def follow(chat_id: str, request: Request, db: Session = Depends(get_db)):
    """Streams the chat's running turn from what it has so far."""
    try:
        _service(request, db).chat(chat_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    db.close()
    lines = from_thread.run_sync(follow_turn, chat_id)
    if lines is None:
        return Response(status_code=204)
    return _stream(lines)


@router.post("/chats/{chat_id}/stop", status_code=204)
def stop(chat_id: str, request: Request, db: Session = Depends(get_db)):
    """Stops the chat's running turn, which keeps what it wrote. Idle chats stay as they are."""
    service = _service(request, db)
    _require_csrf(request, db)
    try:
        service.chat(chat_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    from_thread.run_sync(stop_turn, chat_id)
    return Response(status_code=204)


@router.get(
    "/images/{image_id}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
def image(image_id: int, request: Request, db: Session = Depends(get_db)):
    try:
        data = _service(request, db).image(image_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    # A returned response skips the router's no_store header.
    return Response(
        data, media_type="image/jpeg", headers={"Cache-Control": "no-store"}
    )


def _refuse_images(model: AssistantModel) -> None:
    if model.reads_images is False:
        raise HTTPException(
            status_code=400, detail="The Assistant's model doesn't accept images."
        )


@router.post("/messages/stream", response_class=StreamingResponse)
def send_message(
    data: Annotated[AssistantMessageIn, Form(media_type="multipart/form-data")],
    request: Request,
    db: Session = Depends(get_db),
    model: AssistantModel = Depends(get_assistant_model),
    session_factory: Callable[[], Session] = Depends(get_stream_session_factory),
):
    service = _service(request, db)
    _require_csrf(request, db)
    if data.images:
        _refuse_images(model)
    try:
        images = tuple(model_image(image.file) for image in data.images)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        turn = service.new_turn(chat_id=data.chat_id, text=data.message, images=images)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AssistantConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # The turn opens its own sessions; this one would hold a connection until it ends.
    db.close()
    return _start(request, turn, model, session_factory)


@router.post("/chats/{chat_id}/retry/stream", response_class=StreamingResponse)
def retry(
    chat_id: str,
    request: Request,
    db: Session = Depends(get_db),
    model: AssistantModel = Depends(get_assistant_model),
    session_factory: Callable[[], Session] = Depends(get_stream_session_factory),
):
    service = _service(request, db)
    _require_csrf(request, db)
    try:
        turn = service.retry_turn(chat_id)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AssistantConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if turn.images:
        _refuse_images(model)
    # The turn opens its own sessions; this one would hold a connection until it ends.
    db.close()
    return _start(request, turn, model, session_factory)


@router.post("/chats/{chat_id}/approvals/stream", response_class=StreamingResponse)
def decide(
    chat_id: str,
    data: AssistantDecisionIn,
    request: Request,
    db: Session = Depends(get_db),
    model: AssistantModel = Depends(get_assistant_model),
    session_factory: Callable[[], Session] = Depends(get_stream_session_factory),
):
    service = _service(request, db)
    _require_csrf(request, db)
    try:
        turn = service.decide(chat_id, data.item_id, approve=data.approve)
    except AssistantNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AssistantConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # The turn opens its own sessions; this one would hold a connection until it ends.
    db.close()
    return _start(request, turn, model, session_factory)
