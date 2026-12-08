"""The Assistant: chats stored on the server, agent turns, and the stream clients render.

A turn runs in a background task, one per chat, and finishes and saves whether or
not a client reads it. Each HTTP response that streams it reads its own queue, and a
client that left can follow the turn again from what it has so far. Stop cancels the
run through pydantic-ai, which keeps the partial messages, and the turn is still saved.

A write tool ends the run with an approval card. Deciding it applies the stored plan
and records the tool result in one commit, and only then does the same turn continue.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Annotated, Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import UploadFile
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic.json_schema import SkipJsonSchema
from pydantic_ai import Agent, AgentRunEvents, RunContext, Tool, UsageLimits
from pydantic_ai.exceptions import ModelHTTPError, UsageLimitExceeded
from pydantic_ai.messages import (
    BinaryContent,
    DeferredToolRequestsEvent,
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    PartEndEvent,
    RetryPromptPart,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai.toolsets import FunctionToolset, WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.ui import UIEventStream
from pydantic_ai.usage import RunUsage
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from expenses.ai.assistant_actions import (
    ActionConflict,
    ApprovalCard,
    Proposal,
    apply_action,
    propose_change,
)
from expenses.ai.assistant_tools import (
    INSTRUCTIONS,
    REFERENCE_END,
    REFERENCE_SECTION,
    REFERENCE_START,
    TOOLS,
    AssistantClient,
    AssistantReader,
    reference_block,
    tool_detail,
    tool_label,
    with_amounts,
)
from expenses.ai.usage import (
    apply_usage_metadata,
    chat_input_trace,
    chat_output_trace,
    usage_metadata,
)
from expenses.core.app_logging import get_logger, log_event
from expenses.core.body_limit import ASSISTANT_IMAGES
from expenses.core.config import get_settings
from expenses.core.localization import language, translate
from expenses.core.response_model import OutModel
from expenses.db.models import (
    AssistantAction,
    AssistantChat,
    AssistantTurn,
    AssistantTurnImage,
    LLMJob,
    User,
)

logger = get_logger("expenses.ai.assistant")

# Text that grows past this or breaks a line is the answer, not a note about the next step.
PROMOTE_AT = 160
HISTORY_TURNS = 20
# The latest images history sends again; older questions keep only their text.
HISTORY_IMAGES = 8
# Turns an opened chat shows, newest last, so a long-running chat stays light.
CHAT_TURNS = 100
# Lines a turn holds for a client that stopped reading before it drops that client,
# which follows the turn again once it's back. The run never waits for a client.
STREAM_BUFFER_LINES = 1024
# Caps a turn's model output, reasoning included. It is checked here rather than
# sent to the backend, so models with a smaller output limit still accept requests.
TURN_OUTPUT_TOKENS = 100_000
# How long shutdown waits for the turns it stops to save.
SHUTDOWN_SAVE_SECONDS = 5
TurnStatus = Literal["completed", "stopped", "failed"]


class ThinkingItem(OutModel):
    kind: Literal["thinking"] = "thinking"
    id: str
    # Empty when the provider keeps its reasoning hidden.
    text: str
    seconds: int | None = None
    state: Literal["active", "done"]


class NoteItem(OutModel):
    """What the model says about its next step before it calls a tool."""

    kind: Literal["note"] = "note"
    id: str
    text: str
    state: Literal["active", "done"]


class ToolItem(OutModel):
    kind: Literal["tool"] = "tool"
    id: str
    name: str
    label: str
    detail: str | None = None
    state: Literal["running", "done", "failed", "stopped"]


class TextItem(OutModel):
    kind: Literal["text"] = "text"
    id: str
    text: str
    state: Literal["streaming", "done"]


class ApprovalItem(OutModel):
    """A change the model proposed. Nothing changes until the user approves it."""

    kind: Literal["approval"] = "approval"
    # approval-<random>, so a tool call id a backend reuses never names another card.
    # Older saved cards use approval-<tool call id>.
    id: str
    card: ApprovalCard
    state: Literal["pending", "applied", "dismissed", "failed"]
    # Why an approved change couldn't be applied.
    message: str | None = None
    # The proposed change this card applies; set when the turn is saved. Internal,
    # so it stays out of the API contract.
    action_id: SkipJsonSchema[int | None] = None


AssistantItem = Annotated[
    ThinkingItem | NoteItem | ToolItem | TextItem | ApprovalItem,
    Field(discriminator="kind"),
]
ITEMS = TypeAdapter(list[AssistantItem])


class AssistantMessageIn(BaseModel):
    """A question, sent as a form so it can carry images."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    chat_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    message: str = Field(min_length=1, max_length=8_000)
    images: list[UploadFile] = Field(default=[], max_length=ASSISTANT_IMAGES)


class AssistantCapabilitiesOut(OutModel):
    # False only when the model's backend says it accepts no images.
    images: bool


class AssistantChatSummaryOut(OutModel):
    id: str
    title: str
    updated_at: datetime


class AssistantTurnOut(OutModel):
    id: int
    user_text: str
    # The ids of the images sent with the question.
    images: list[int]
    items: list[AssistantItem]
    status: TurnStatus
    error: str | None
    created_at: datetime


class AssistantRunningTurnOut(OutModel):
    """The turn still running in a chat, as far as it got."""

    user_text: str
    # The ids of the images sent with the question; a new question's images are
    # saved when its turn ends.
    images: list[int]
    items: list[AssistantItem]


class AssistantChatOut(AssistantChatSummaryOut):
    # Without the turn that is running, which a retry or a decided card rewrites.
    turns: list[AssistantTurnOut]
    running: AssistantRunningTurnOut | None


class AssistantNotFoundError(LookupError):
    pass


class AssistantConflictError(Exception):
    pass


STILL_ANSWERING = "The Assistant is still answering in this chat."


class AssistantDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(pattern=r"^approval-", max_length=120)
    approve: bool


ChatDays = Literal[7, 14, 30, 90]


class AssistantSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chat_days: ChatDays


class AssistantSettingsOut(OutModel):
    chat_days: int


@dataclass(frozen=True)
class AssistantModel:
    model: Model
    settings: ModelSettings
    # The configured backend's name and kind.
    backend: str
    llm_provider: str
    # Whether the model accepts images; None when its backend doesn't say.
    reads_images: bool | None = None


def _item_id() -> str:
    return uuid4().hex[:12]


@dataclass
class AssistantEventStream(
    UIEventStream[None, dict[str, Any], AssistantReader, str | DeferredToolRequests]
):
    """Turns pydantic-ai events into item upserts and text deltas."""

    items: list[AssistantItem] = field(default_factory=list)
    error: Exception | None = None
    # Write tool calls waiting for the user, by tool call id, with the tool's name
    # and the id of their card.
    proposals: dict[str, tuple[str, Proposal, str]] = field(default_factory=dict)
    _text: NoteItem | TextItem | None = None
    _thinking: ThinkingItem | None = None
    _thinking_started: float = 0.0
    _tools: dict[str, ToolItem] = field(default_factory=dict)

    @property
    def content_type(self) -> str:
        return "application/x-ndjson"

    def encode_event(self, event: dict[str, Any]) -> str:
        return json.dumps(event, ensure_ascii=False) + "\n"

    def _upsert(self, item: AssistantItem) -> dict[str, Any]:
        for index, existing in enumerate(self.items):
            if existing.id == item.id:
                self.items[index] = item
                break
        else:
            self.items.append(item)
        return {"type": "item", "item": item.model_dump(mode="json")}

    def _promote_if_ready(self) -> bool:
        text = self._text
        if isinstance(text, NoteItem) and (
            "\n" in text.text.strip() or len(text.text) >= PROMOTE_AT
        ):
            self._text = TextItem(id=text.id, text=text.text, state="streaming")
            return True
        return False

    def _append_text(self, content: str) -> list[dict[str, Any]]:
        if self._text is None:
            content = content.lstrip()
            if not content:
                return []
            self._text = NoteItem(id=_item_id(), text=content, state="active")
            self._promote_if_ready()
            return [self._upsert(self._text)]
        self._text.text += content
        if self._promote_if_ready():
            return [self._upsert(self._text)]
        return [{"type": "delta", "id": self._text.id, "text": content}]

    async def handle_text_start(
        self, part: TextPart, follows_text: bool = False
    ) -> AsyncIterator[dict[str, Any]]:
        if not follows_text:
            self._text = None
        for event in self._append_text(part.content):
            yield event

    async def handle_text_delta(
        self, delta: TextPartDelta
    ) -> AsyncIterator[dict[str, Any]]:
        for event in self._append_text(delta.content_delta):
            yield event

    async def handle_part_end(
        self, event: PartEndEvent
    ) -> AsyncIterator[dict[str, Any]]:
        if not isinstance(event.part, TextPart):
            async for item_event in super().handle_part_end(event):
                yield item_event
            return
        if event.next_part_kind == "text" or self._text is None:
            return
        # Text right before a tool call stays a note; any other text is the answer.
        if isinstance(self._text, NoteItem) and event.next_part_kind not in (
            "tool-call",
            "builtin-tool-call",
        ):
            self._text = TextItem(
                id=self._text.id, text=self._text.text, state="streaming"
            )
        self._text.text = self._text.text.rstrip()
        self._text.state = "done"
        yield self._upsert(self._text)
        self._text = None

    async def handle_thinking_start(
        self, part: ThinkingPart, follows_thinking: bool = False
    ) -> AsyncIterator[dict[str, Any]]:
        if follows_thinking and self._thinking is not None:
            if part.content:
                self._thinking.text += part.content
                yield {"type": "delta", "id": self._thinking.id, "text": part.content}
            return
        self._thinking = ThinkingItem(id=_item_id(), text=part.content, state="active")
        self._thinking_started = perf_counter()
        yield self._upsert(self._thinking)

    async def handle_thinking_delta(
        self, delta: ThinkingPartDelta
    ) -> AsyncIterator[dict[str, Any]]:
        if self._thinking is not None and delta.content_delta:
            self._thinking.text += delta.content_delta
            yield {
                "type": "delta",
                "id": self._thinking.id,
                "text": delta.content_delta,
            }

    def _end_thinking(self, thinking: ThinkingItem) -> None:
        thinking.seconds = max(1, round(perf_counter() - self._thinking_started))
        thinking.state = "done"

    async def handle_thinking_end(
        self,
        part: ThinkingPart,  # noqa: ARG002 - UIEventStream passes the part.
        followed_by_thinking: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        if followed_by_thinking or self._thinking is None:
            return
        self._end_thinking(self._thinking)
        yield self._upsert(self._thinking)
        self._thinking = None

    async def handle_function_tool_call(
        self, event: FunctionToolCallEvent
    ) -> AsyncIterator[dict[str, Any]]:
        part = event.part
        try:
            args = part.args_as_dict()
        except ValueError:
            args = {}
        item = ToolItem(
            id=f"tool-{part.tool_call_id}",
            name=part.tool_name,
            label=tool_label(part.tool_name, args),
            state="running",
        )
        self._tools[part.tool_call_id] = item
        yield self._upsert(item)

    async def handle_function_tool_result(
        self, event: FunctionToolResultEvent
    ) -> AsyncIterator[dict[str, Any]]:
        part = event.part
        item = self._tools.pop(part.tool_call_id, None)
        if item is None:
            return
        if isinstance(part, RetryPromptPart):
            item.state = "failed"
        elif part.outcome == "interrupted":
            item.state = "stopped"
        elif part.outcome == "success" and isinstance(part.content, dict):
            if part.content.get("ok") is False:
                item.state = "failed"
            else:
                item.state = "done"
                item.detail = tool_detail(item.name, part.content)
        else:
            item.state = "done" if part.outcome == "success" else "failed"
        yield self._upsert(item)

    async def handle_deferred_tool_requests(
        self, event: DeferredToolRequestsEvent
    ) -> AsyncIterator[dict[str, Any]]:
        for part in event.requests.approvals:
            proposal = Proposal.model_validate(
                event.requests.metadata[part.tool_call_id]
            )
            item_id = f"approval-{_item_id()}"
            self.proposals[part.tool_call_id] = (part.tool_name, proposal, item_id)
            tool = self._tools.pop(part.tool_call_id, None)
            if tool is not None:
                tool.state = "done"
                yield self._upsert(tool)
            yield self._upsert(
                ApprovalItem(id=item_id, card=proposal.card, state="pending")
            )

    async def on_error(self, error: Exception) -> AsyncIterator[dict[str, Any]]:
        self.error = error
        return
        yield

    def finish(self, status: TurnStatus) -> list[dict[str, Any]]:
        """Settles items a stopped or failed run left open."""
        events = []
        for item in self.items:
            match item:
                case ThinkingItem(state="active"):
                    self._end_thinking(item)
                case NoteItem(state="active") | TextItem(state="streaming"):
                    item.state = "done"
                case ToolItem(state="running"):
                    item.state = "stopped" if status == "stopped" else "failed"
                case ApprovalItem(state="pending") if status != "completed":
                    item.state = "dismissed"
                case _:
                    continue
            events.append({"type": "item", "item": item.model_dump(mode="json")})
        return events

    @property
    def answer(self) -> str:
        return "\n\n".join(item.text for item in self.items if item.kind == "text")


def _agent(model: AssistantModel) -> Agent[AssistantReader, str | DeferredToolRequests]:
    return Agent(
        model.model,
        model_settings=model.settings,
        deps_type=AssistantReader,
        output_type=[str, DeferredToolRequests],
        # No tool is strict: Anthropic rejects the grammar compiled from
        # propose_change's union of change kinds as too large. The server validates
        # every change before it shows a card.
        toolsets=[
            _ReleasingToolset(
                FunctionToolset(
                    [
                        *(
                            Tool(tool, takes_ctx=True, sequential=True)
                            for tool in TOOLS
                        ),
                        Tool(propose_change, takes_ctx=True, sequential=True),
                    ]
                )
            )
        ],
        instructions=INSTRUCTIONS
        + (
            "\nWrite user-facing replies in German. In replies, call the built-in Uncategorized category „Ohne Kategorie“. Keep the stored name in tool calls."
            if language.get() == "de"
            else ""
        ),
    )


class _ReleasingToolset(WrapperToolset[AssistantReader]):
    """Ends each tool's read, so a turn holds no pooled connection while it waits
    for the model."""

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[AssistantReader],
        tool: ToolsetTool[AssistantReader],
    ) -> Any:
        try:
            return await super().call_tool(name, tool_args, ctx, tool)
        finally:
            # Tools only read.
            ctx.deps.session.rollback()


def _failure_message(
    error: Exception, *, images_from: Literal["question", "history"] | None
) -> str:
    if isinstance(error, UsageLimitExceeded):
        return "This question needed too many steps. Try asking for less at once."
    if isinstance(error, ModelHTTPError) and error.status_code in (401, 403):
        return "The AI backend rejected the server's credentials."
    if isinstance(error, ModelHTTPError) and error.status_code == 429:
        return "The AI backend is busy or over its limit. Try again in a moment."
    # Providers answer an image a model can't read with differing client errors.
    if (
        isinstance(error, ModelHTTPError)
        and 400 <= error.status_code < 500
        and error.status_code != 402
    ):
        if images_from == "question":
            return "The Assistant's model doesn't accept images. Send the question without them."
        # A question without images fails for other reasons too, so the error must
        # name them.
        if images_from == "history" and "image" in str(error.body).lower():
            return "The Assistant's model doesn't accept the images earlier in this chat. Ask in a new chat."
    return "The Assistant couldn't finish this answer. Try again."


def _title(text: str) -> str:
    first_line = text.strip().splitlines()[0]
    return first_line if len(first_line) <= 80 else first_line[:79].rstrip() + "…"


@dataclass(frozen=True)
class TurnRequest:
    user_id: int
    chat_id: str
    title: str
    user_text: str
    # JPEGs sent with the question.
    images: tuple[bytes, ...] = ()
    # Retry replaces this turn and every later one.
    replace_seq: int | None = None
    # When the retried turn was saved; a different time means another save replaced it.
    replace_saved_at: datetime | None = None
    # Continues this turn after the user decided its approval cards.
    continue_seq: int | None = None


class AssistantService:
    def __init__(self, session: Session, *, user_id: int) -> None:
        self.session = session
        self.user_id = user_id

    def settings(self) -> AssistantSettingsOut:
        user = self.session.get_one(User, self.user_id)
        return AssistantSettingsOut(chat_days=user.assistant_chat_days)

    def update_settings(self, data: AssistantSettingsIn) -> AssistantSettingsOut:
        user = self.session.get_one(User, self.user_id)
        user.assistant_chat_days = data.chat_days
        self.session.commit()
        return AssistantSettingsOut(chat_days=user.assistant_chat_days)

    def chats(self, limit: int = 50) -> list[AssistantChat]:
        return list(
            self.session.scalars(
                select(AssistantChat)
                .where(AssistantChat.user_id == self.user_id)
                .order_by(AssistantChat.updated_at.desc())
                .limit(limit)
            )
        )

    def chat(self, chat_id: str) -> AssistantChat:
        chat = self.session.get(AssistantChat, chat_id)
        if chat is None or chat.user_id != self.user_id:
            raise AssistantNotFoundError("Chat not found")
        return chat

    def chat_out(self, chat_id: str) -> AssistantChatOut:
        chat = self.chat(chat_id)
        # Read before the turns: a turn that saves in between then shows twice until
        # the client follows it, instead of not at all.
        live = _LIVE.get(chat.id)
        turns = self.session.scalars(
            select(AssistantTurn)
            .where(AssistantTurn.chat_id == chat.id)
            .order_by(AssistantTurn.seq.desc())
            .limit(CHAT_TURNS)
        ).all()
        # A retry or a decided card rewrites the chat's last turn as it runs.
        rewrites = (
            None
            if live is None
            else live.request.continue_seq
            if live.request.continue_seq is not None
            else live.request.replace_seq
        )
        images: dict[int, list[int]] = {}
        for image_id, turn_id in self.session.execute(
            select(AssistantTurnImage.id, AssistantTurnImage.turn_id)
            .where(AssistantTurnImage.turn_id.in_([turn.id for turn in turns]))
            .order_by(AssistantTurnImage.id)
        ):
            images.setdefault(turn_id, []).append(image_id)
        return AssistantChatOut(
            id=chat.id,
            title=chat.title,
            updated_at=chat.updated_at,
            turns=[
                AssistantTurnOut(
                    id=turn.id,
                    user_text=turn.user_text,
                    images=images.get(turn.id, []),
                    items=ITEMS.validate_json(turn.items_json),
                    status=turn.status,
                    error=turn.error_message,
                    created_at=turn.created_at,
                )
                for turn in reversed(turns)
                if rewrites is None or turn.seq < rewrites
            ],
            running=None
            if live is None
            else AssistantRunningTurnOut(
                user_text=live.request.user_text,
                images=next(
                    (images.get(turn.id, []) for turn in turns if turn.seq == rewrites),
                    [],
                ),
                # The run adds to its items meanwhile, so this reads a copy.
                items=list(live.items),
            ),
        )

    def image(self, image_id: int) -> bytes:
        data = self.session.scalar(
            select(AssistantTurnImage.data)
            .join(AssistantTurn, AssistantTurn.id == AssistantTurnImage.turn_id)
            .join(AssistantChat, AssistantChat.id == AssistantTurn.chat_id)
            .where(
                AssistantTurnImage.id == image_id,
                AssistantChat.user_id == self.user_id,
            )
        )
        if data is None:
            raise AssistantNotFoundError("Image not found")
        return data

    def _last_turn(self, chat_id: str) -> AssistantTurn | None:
        return self.session.scalars(
            select(AssistantTurn)
            .where(AssistantTurn.chat_id == chat_id)
            .order_by(AssistantTurn.seq.desc())
            .limit(1)
        ).first()

    def delete_chat(self, chat_id: str) -> None:
        chat = self.chat(chat_id)
        self.session.execute(
            delete(AssistantTurn).where(AssistantTurn.chat_id == chat.id)
        )
        self.session.execute(
            update(AssistantAction)
            .where(
                AssistantAction.chat_id == chat.id,
                AssistantAction.status == "proposed",
            )
            .values(status="dismissed", decided_at=datetime.utcnow())
        )
        self.session.delete(chat)
        self.session.commit()

    def _claim(self, action: AssistantAction, status: str) -> bool:
        """Moves a proposed action on; False when another request decided it first."""
        result = self.session.execute(
            update(AssistantAction)
            .where(
                AssistantAction.id == action.id,
                AssistantAction.status == "proposed",
            )
            .values(status=status, decided_at=datetime.utcnow())
        )
        return result.rowcount == 1

    def _action_for(self, chat_id: str, item: ApprovalItem) -> AssistantAction | None:
        if item.action_id is not None:
            return self.session.get(AssistantAction, item.action_id)
        # An older card names its tool call; a reused id belongs to the latest action.
        return self.session.scalar(
            select(AssistantAction)
            .where(
                AssistantAction.chat_id == chat_id,
                AssistantAction.tool_call_id == item.id.removeprefix("approval-"),
            )
            .order_by(AssistantAction.id.desc())
            .limit(1)
        )

    def _lock_chat(self, chat: AssistantChat) -> None:
        """Takes the write lock, so the turn read next stays current until commit and
        two decisions on one turn cannot overwrite each other."""
        chat.updated_at = datetime.utcnow()
        self.session.flush()
        self.session.expire_all()

    def _dismiss_pending(self, chat: AssistantChat) -> None:
        """Closes cards the user left undecided, so the model hears nothing changed."""
        turn = self._last_turn(chat.id)
        if turn is None or not any(
            isinstance(item, ApprovalItem) and item.state == "pending"
            for item in ITEMS.validate_json(turn.items_json)
        ):
            return
        self._lock_chat(chat)
        turn = self._last_turn(chat.id)
        assert turn is not None
        items = ITEMS.validate_json(turn.items_json)
        pending = [
            item
            for item in items
            if isinstance(item, ApprovalItem) and item.state == "pending"
        ]
        messages_json = turn.messages_json
        for item in pending:
            action = self._action_for(chat.id, item)
            if action is None or not self._claim(action, "dismissed"):
                continue
            item.state = "dismissed"
            messages_json = _with_tool_return(
                messages_json,
                ToolReturnPart(
                    tool_name=action.kind,
                    content={
                        "ok": False,
                        "status": "dismissed",
                        "message": translate(
                            "The user moved on without approving this. Nothing changed."
                        ),
                    },
                    tool_call_id=action.tool_call_id,
                ),
            )
        turn.items_json = ITEMS.dump_json(items).decode()
        turn.messages_json = messages_json
        self.session.commit()

    def new_turn(
        self, *, chat_id: str | None, text: str, images: tuple[bytes, ...] = ()
    ) -> TurnRequest:
        if chat_id is None:
            # Saved before the turn runs, so a client that leaves finds it in Recents.
            now = datetime.now(UTC).replace(tzinfo=None)
            chat = AssistantChat(
                id=uuid4().hex,
                user_id=self.user_id,
                title=_title(text),
                created_at=now,
                updated_at=now,
            )
            self.session.add(chat)
            self.session.commit()
        else:
            chat = self.chat(chat_id)
            _require_idle(chat.id)
            self._dismiss_pending(chat)
        return TurnRequest(
            user_id=self.user_id,
            chat_id=chat.id,
            title=chat.title,
            user_text=text,
            images=images,
        )

    def retry_turn(self, chat_id: str) -> TurnRequest:
        chat = self.chat(chat_id)
        _require_idle(chat.id)
        last = self._last_turn(chat.id)
        if last is None:
            raise AssistantNotFoundError("This chat has nothing to retry")
        if any(
            isinstance(item, ApprovalItem) and item.state == "applied"
            for item in ITEMS.validate_json(last.items_json)
        ):
            raise AssistantConflictError(
                "This answer changed your data, so it can't run again. "
                "Ask the Assistant to undo the change instead."
            )
        return TurnRequest(
            user_id=self.user_id,
            chat_id=chat.id,
            title=chat.title,
            user_text=last.user_text,
            # Retry deletes the turn, so its images go with the request.
            images=tuple(
                self.session.scalars(
                    select(AssistantTurnImage.data)
                    .where(AssistantTurnImage.turn_id == last.id)
                    .order_by(AssistantTurnImage.id)
                )
            ),
            replace_seq=last.seq,
            replace_saved_at=last.created_at,
        )

    def decide(self, chat_id: str, item_id: str, *, approve: bool) -> TurnRequest:
        """Applies or dismisses a proposed change and records what the model hears.

        The change, the card's state, and the tool result commit together, so the
        turn can continue, or fail to, without the change applying twice.
        """
        chat = self.chat(chat_id)
        _require_idle(chat.id)
        self._lock_chat(chat)
        turn = self._last_turn(chat.id)
        items = ITEMS.validate_json(turn.items_json) if turn else []
        item = next(
            (
                item
                for item in items
                if isinstance(item, ApprovalItem) and item.id == item_id
            ),
            None,
        )
        action = self._action_for(chat.id, item) if item is not None else None
        if turn is None or item is None or action is None:
            self.session.rollback()
            raise AssistantNotFoundError("This change is no longer waiting for you")
        if item.state != "pending" or not self._claim(
            action, "applied" if approve else "dismissed"
        ):
            self.session.rollback()
            raise AssistantConflictError("This change was already decided")
        content: dict[str, Any]
        if approve:
            try:
                with self.session.begin_nested():
                    content = with_amounts(apply_action(self.session, action))
                item.state = "applied"
            except ActionConflict as exc:
                action.status = "failed"
                item.state = "failed"
                item.message = translate(exc.message)
                content = {"ok": False, "status": "conflict", "message": item.message}
        else:
            item.state = "dismissed"
            content = {
                "ok": False,
                "status": "dismissed",
                "message": translate("The user dismissed this. Nothing changed."),
            }
        turn.items_json = ITEMS.dump_json(items).decode()
        turn.messages_json = _with_tool_return(
            turn.messages_json,
            ToolReturnPart(
                tool_name=action.kind,
                content=content,
                tool_call_id=action.tool_call_id,
            ),
        )
        chat.updated_at = datetime.utcnow()
        self.session.commit()
        log_event(
            logger,
            logging.INFO,
            "assistant_action_decided",
            chat_id=chat.id,
            action_id=action.id,
            kind=action.kind,
            state=item.state,
        )
        return TurnRequest(
            user_id=self.user_id,
            chat_id=chat.id,
            title=chat.title,
            user_text=turn.user_text,
            continue_seq=turn.seq,
        )


def prune_chats(session: Session, now: datetime) -> int:
    """Deletes each user's chats and change records older than they keep chats."""
    deleted = 0
    for user_id, days in session.execute(select(User.id, User.assistant_chat_days)):
        cutoff = now - timedelta(days=days)
        stale = select(AssistantChat.id).where(
            AssistantChat.user_id == user_id, AssistantChat.updated_at < cutoff
        )
        session.execute(delete(AssistantTurn).where(AssistantTurn.chat_id.in_(stale)))
        deleted += session.execute(
            delete(AssistantChat).where(
                AssistantChat.user_id == user_id, AssistantChat.updated_at < cutoff
            )
        ).rowcount
        # A change stays undoable while its chat is kept.
        session.execute(
            delete(AssistantAction).where(
                AssistantAction.user_id == user_id,
                AssistantAction.created_at < cutoff,
                AssistantAction.chat_id.not_in(
                    select(AssistantChat.id).where(AssistantChat.user_id == user_id)
                ),
            )
        )
    session.commit()
    return deleted


def _with_tool_return(messages_json: str, part: ToolReturnPart) -> str:
    """Adds a tool result to the request that answers the model's tool calls."""
    messages = ModelMessagesTypeAdapter.validate_json(messages_json)
    last = messages[-1]
    if isinstance(last, ModelRequest):
        messages[-1] = replace(last, parts=[*last.parts, part])
    else:
        messages.append(ModelRequest(parts=[part]))
    return ModelMessagesTypeAdapter.dump_json(messages).decode()


def _without_images(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The messages without the question's images, which the turn stores once."""
    return [
        replace(
            message,
            parts=[
                replace(
                    part,
                    content=[
                        content
                        for content in part.content
                        if not isinstance(content, BinaryContent)
                    ],
                )
                if isinstance(part, UserPromptPart)
                and not isinstance(part.content, str)
                else part
                for part in message.parts
            ],
        )
        if isinstance(message, ModelRequest)
        else message
        for message in messages
    ]


def _with_images(
    messages: list[ModelMessage], images: list[bytes]
) -> list[ModelMessage]:
    """Puts a turn's images back after its question, which alone has list content."""
    for index, message in enumerate(messages):
        if not isinstance(message, ModelRequest):
            continue
        for part_index, part in enumerate(message.parts):
            if isinstance(part, UserPromptPart) and not isinstance(part.content, str):
                parts = list(message.parts)
                parts[part_index] = replace(
                    part,
                    content=[
                        *part.content,
                        *(
                            BinaryContent(data, media_type="image/jpeg")
                            for data in images
                        ),
                    ],
                )
                return [
                    *messages[:index],
                    replace(message, parts=parts),
                    *messages[index + 1 :],
                ]
    return messages


def _turn_images(
    session: Session, turn_ids: list[int], limit: int | None = None
) -> dict[int, list[bytes]]:
    """The turns' images in the order sent, only the latest `limit` of them."""
    rows = session.execute(
        select(AssistantTurnImage.turn_id, AssistantTurnImage.data)
        .where(AssistantTurnImage.turn_id.in_(turn_ids))
        .order_by(AssistantTurnImage.id.desc())
        .limit(limit)
    ).all()
    images: dict[int, list[bytes]] = {}
    for turn_id, data in reversed(rows):
        images.setdefault(turn_id, []).append(data)
    return images


def _history(
    session: Session, chat_id: str, before_seq: int | None, *, images: bool
) -> list[ModelMessage]:
    """The chat's recent turns as model messages, with their images unless the
    model is known not to accept any."""
    query = select(AssistantTurn.id, AssistantTurn.messages_json).where(
        AssistantTurn.chat_id == chat_id
    )
    if before_seq is not None:
        query = query.where(AssistantTurn.seq < before_seq)
    rows = session.execute(
        query.order_by(AssistantTurn.seq.desc()).limit(HISTORY_TURNS)
    ).all()
    turns = [
        (turn_id, ModelMessagesTypeAdapter.validate_json(messages_json))
        for turn_id, messages_json in reversed(rows)
    ]
    # A failed turn keeps its images for a retry, but has no question to carry them.
    turn_images = (
        _turn_images(
            session, [turn_id for turn_id, turn in turns if turn], HISTORY_IMAGES
        )
        if images
        else {}
    )
    messages: list[ModelMessage] = []
    for turn_id, turn in turns:
        if turn_id in turn_images:
            turn = _with_images(turn, turn_images[turn_id])
        messages.extend(turn)
    return messages


def _seen_reference(history: list[ModelMessage]) -> dict[str, str]:
    """The latest of each reference section the model can see in this history."""
    seen: dict[str, str] = {}
    for message in history:
        for part in message.parts:
            if not isinstance(part, UserPromptPart):
                continue
            # A question with images is a list that starts with its text.
            text = part.content if isinstance(part.content, str) else part.content[0]
            if isinstance(text, str) and text.startswith(REFERENCE_START):
                block = text.removeprefix(REFERENCE_START)
                block = block.split(REFERENCE_END, 1)[0]
                seen.update(REFERENCE_SECTION.findall(block))
    return seen


def _line(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


@dataclass(eq=False)
class _LiveTurn:
    """A turn running in the background, and the responses streaming it."""

    request: TurnRequest
    # The turn's items so far, which the run updates in place.
    items: list[AssistantItem] = field(default_factory=list)
    listeners: set[asyncio.Queue[str | None]] = field(default_factory=set)
    events: AgentRunEvents[str | DeferredToolRequests] | None = None
    stop_requested: bool = False
    task: asyncio.Task[None] | None = None

    def stop(self) -> None:
        self.stop_requested = True
        if self.events is not None:
            self.events.cancel()

    def send(self, line: str | None) -> None:
        for queue in list(self.listeners):
            if line is not None and queue.qsize() >= STREAM_BUFFER_LINES:
                # The response ends, and its client follows the turn again later.
                self.listeners.discard(queue)
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(line)

    def follow(self) -> AsyncIterator[str]:
        """Streams the turn from its start line and the items it has so far."""
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        queue.put_nowait(
            _line(
                {
                    "type": "start",
                    "chat_id": self.request.chat_id,
                    "title": self.request.title,
                }
            )
        )
        for item in self.items:
            queue.put_nowait(
                _line({"type": "item", "item": item.model_dump(mode="json")})
            )
        self.listeners.add(queue)
        return self._read(queue)

    async def _read(self, queue: asyncio.Queue[str | None]) -> AsyncIterator[str]:
        try:
            while (line := await queue.get()) is not None:
                yield line
        finally:
            # A client that leaves stops reading; the turn runs on.
            self.listeners.discard(queue)


# Running turns by chat. The app runs in one process, so this holds every turn.
_LIVE: dict[str, _LiveTurn] = {}


def _require_idle(chat_id: str) -> None:
    if chat_id in _LIVE:
        raise AssistantConflictError(STILL_ANSWERING)


def stream_turn(
    request: TurnRequest,
    *,
    model: AssistantModel,
    session_factory: Callable[[], Session],
    client: AssistantClient,
) -> AsyncIterator[str]:
    """Starts the turn in the background and streams it from its first line.

    Runs on the event loop. The turn finishes and saves whether or not anyone reads.
    """
    _require_idle(request.chat_id)
    live = _LiveTurn(request)
    lines = live.follow()
    live.task = asyncio.create_task(
        _run_turn(request, model, session_factory, client, live)
    )
    _LIVE[request.chat_id] = live
    return lines


def follow_turn(chat_id: str) -> AsyncIterator[str] | None:
    """Streams the chat's running turn from what it has so far, or None when idle.

    Runs on the event loop.
    """
    live = _LIVE.get(chat_id)
    return live.follow() if live is not None else None


def stop_turn(chat_id: str) -> None:
    """Stops the chat's running turn, which saves what it wrote. Runs on the event loop."""
    if (live := _LIVE.get(chat_id)) is not None:
        live.stop()


async def stop_turns() -> None:
    """Stops every running turn and waits for them to save, as the app shuts down."""
    tasks = [live.task for live in _LIVE.values() if live.task is not None]
    for live in _LIVE.values():
        live.stop()
    if tasks:
        await asyncio.wait(tasks, timeout=SHUTDOWN_SAVE_SECONDS)


async def _run_turn(
    request: TurnRequest,
    model: AssistantModel,
    session_factory: Callable[[], Session],
    client: AssistantClient,
    live: _LiveTurn,
) -> None:
    def put(event: dict[str, Any]) -> None:
        live.send(_line(event))

    session = session_factory()
    deps: AssistantReader | None = None
    try:
        prompt: str | None = request.user_text
        items = live.items
        with_images = model.reads_images is not False
        if request.continue_seq is None:
            history = _history(
                session, request.chat_id, request.replace_seq, images=with_images
            )
        else:
            turn = _turn(session, request.chat_id, request.continue_seq)
            items[:] = ITEMS.validate_json(turn.items_json)
            approvals = [item for item in items if isinstance(item, ApprovalItem)]
            for item in approvals:
                put({"type": "item", "item": item.model_dump(mode="json")})
            if any(item.state == "pending" for item in approvals):
                put({"type": "end", "status": "completed"})
                return
            prompt = None
            current = ModelMessagesTypeAdapter.validate_json(turn.messages_json)
            if with_images and (
                images := _turn_images(session, [turn.id]).get(turn.id)
            ):
                current = _with_images(current, images)
            history = [
                *_history(
                    session, request.chat_id, request.continue_seq, images=with_images
                ),
                *current,
            ]
        now = datetime.now(ZoneInfo(get_settings().timezone))
        deps = AssistantReader(session, user_id=request.user_id, now=now, client=client)
        # The reference rides on the question, not in the instructions, so every
        # request repeats the one before it. A question repeats only the sections
        # that changed since the model last saw them.
        if prompt is not None:
            seen = _seen_reference(history)
            changed = {
                name: text
                for name, text in deps.reference().items()
                if seen.get(name) != text
            }
            if changed:
                prompt = f"{reference_block(changed)}\n\n{prompt}"
        user_prompt: str | list[str | BinaryContent] | None = prompt
        # A question with images stays a list even without them, which marks where
        # history puts them back.
        if prompt is not None and request.images:
            user_prompt = [
                prompt,
                *(
                    BinaryContent(data, media_type="image/jpeg")
                    for data in request.images
                    if with_images
                ),
            ]
        images_from: Literal["question", "history"] | None = None
        if request.images and with_images:
            images_from = "question"
        elif any(
            isinstance(part, UserPromptPart)
            and not isinstance(part.content, str)
            and any(isinstance(content, BinaryContent) for content in part.content)
            for message in history
            for part in message.parts
        ):
            images_from = "history"
        # Returns the connection to the pool while the model runs; tools and the
        # save take one again.
        session.commit()
        stream = AssistantEventStream(items=items)
        started_at = datetime.utcnow()
        started = perf_counter()
        async with _agent(model).run_stream_events(
            user_prompt,
            deps=deps,
            message_history=history,
            usage_limits=UsageLimits(
                request_limit=24,
                tool_calls_limit=24,
                output_tokens_limit=TURN_OUTPUT_TOKENS,
            ),
        ) as events:
            live.events = events
            if live.stop_requested:
                events.cancel()
            async for event in stream.transform_stream(events):
                put(event)
            messages: list[ModelMessage]
            usage: RunUsage
            if stream.cancelled is not None:
                status: TurnStatus = "stopped"
                messages = stream.cancelled.new_messages()
                usage = stream.cancelled.usage
            elif stream.error is not None:
                status = "failed"
                # A failed turn stays visible but adds nothing to the model's history.
                messages = []
                usage = events.usage
            else:
                status = "completed"
                result = events.result
                assert result is not None
                messages = result.new_messages()
                usage = result.usage
        for event in stream.finish(status):
            put(event)
        failure = (
            translate(_failure_message(stream.error, images_from=images_from))
            if stream.error is not None
            else None
        )
        _save_turn(
            session,
            request,
            model=model,
            items=stream.items,
            proposals=stream.proposals,
            messages=messages,
            status=status,
            usage=usage,
            answer=stream.answer,
            history_size=len(history),
            error=repr(stream.error) if stream.error is not None else None,
            failure=failure,
            started_at=started_at,
            duration_ms=int((perf_counter() - started) * 1000),
        )
        end: dict[str, Any] = {"type": "end", "status": status}
        if failure is not None:
            end["message"] = failure
        put(end)
    except Exception as exc:  # noqa: BLE001 - logs the crash and ends the stream
        session.rollback()
        log_event(
            logger,
            logging.ERROR,
            "assistant_turn_crashed",
            chat_id=request.chat_id,
            error=repr(exc),
        )
        put(
            {
                "type": "end",
                "status": "failed",
                "message": translate(
                    "The Assistant couldn't finish this answer. Try again."
                ),
            }
        )
    finally:
        try:
            if deps is not None:
                deps.close()
            session.close()
        finally:
            # Gone before the last line, so a client that reads it finds the turn saved.
            if _LIVE.get(request.chat_id) is live:
                del _LIVE[request.chat_id]
            live.send(None)


def _turn(session: Session, chat_id: str, seq: int) -> AssistantTurn:
    return session.scalars(
        select(AssistantTurn).where(
            AssistantTurn.chat_id == chat_id, AssistantTurn.seq == seq
        )
    ).one()


def _save_turn(
    session: Session,
    request: TurnRequest,
    *,
    model: AssistantModel,
    items: list[AssistantItem],
    proposals: dict[str, tuple[str, Proposal, str]],
    messages: list[ModelMessage],
    status: TurnStatus,
    usage: RunUsage,
    answer: str,
    history_size: int,
    error: str | None,
    failure: str | None,
    started_at: datetime,
    duration_ms: int,
) -> None:
    """Saves the turn, its proposed changes, and its usage in one commit."""
    now = datetime.utcnow()
    chat = session.get(AssistantChat, request.chat_id)
    if chat is not None:
        chat.updated_at = now
        # Writing the chat first takes the write lock, so the reads below stay
        # current until this commits, even when another turn on it finishes now.
        session.flush()
        # A change approved while a retry ran keeps the turn that shows it, and a
        # turn saved again since the retry began keeps that save.
        if request.replace_seq is not None and (
            session.scalar(
                select(AssistantTurn.created_at).where(
                    AssistantTurn.chat_id == chat.id,
                    AssistantTurn.seq == request.replace_seq,
                )
            )
            != request.replace_saved_at
            or any(
                isinstance(item, ApprovalItem) and item.state == "applied"
                for items_json in session.scalars(
                    select(AssistantTurn.items_json).where(
                        AssistantTurn.chat_id == chat.id,
                        AssistantTurn.seq >= request.replace_seq,
                    )
                ).all()
                for item in ITEMS.validate_json(items_json)
            )
        ):
            chat = None
    # A chat deleted while the turn ran stays deleted, and a retry that lost to an
    # approval or another save replaces nothing; only the usage is kept.
    if chat is not None:
        if request.continue_seq is not None:
            turn = _turn(session, chat.id, request.continue_seq)
            turn.items_json = ITEMS.dump_json(items).decode()
            turn.messages_json = ModelMessagesTypeAdapter.dump_json(
                [
                    *ModelMessagesTypeAdapter.validate_json(turn.messages_json),
                    *_without_images(messages),
                ]
            ).decode()
            turn.status = status
            turn.error_message = failure
        else:
            replaced: AssistantTurn | None = None
            if request.replace_seq is not None:
                session.execute(
                    delete(AssistantTurn).where(
                        AssistantTurn.chat_id == chat.id,
                        AssistantTurn.seq > request.replace_seq,
                    )
                )
                # The retried turn is rewritten in place, so its images keep their ids.
                replaced = session.scalars(
                    select(AssistantTurn).where(
                        AssistantTurn.chat_id == chat.id,
                        AssistantTurn.seq == request.replace_seq,
                    )
                ).one_or_none()
                session.execute(
                    update(AssistantAction)
                    .where(
                        AssistantAction.chat_id == chat.id,
                        AssistantAction.status == "proposed",
                    )
                    .values(status="dismissed", decided_at=now)
                )
                seq = request.replace_seq
            else:
                last_seq = session.scalar(
                    select(func.max(AssistantTurn.seq)).where(
                        AssistantTurn.chat_id == chat.id
                    )
                )
                seq = (last_seq or 0) + 1
            turn = replaced or AssistantTurn(
                chat_id=chat.id, seq=seq, user_text=request.user_text
            )
            turn.items_json = ITEMS.dump_json(items).decode()
            turn.messages_json = ModelMessagesTypeAdapter.dump_json(
                _without_images(messages)
            ).decode()
            turn.status = status
            turn.error_message = failure
            turn.created_at = now
            if replaced is None:
                session.add(turn)
                if request.images:
                    session.flush()
                    session.add_all(
                        AssistantTurnImage(turn_id=turn.id, data=data)
                        for data in request.images
                    )
        pending = {
            item.id: item
            for item in items
            if isinstance(item, ApprovalItem) and item.state == "pending"
        }
        for tool_call_id, (tool_name, proposal, item_id) in proposals.items():
            card = pending.get(item_id)
            if card is None:
                continue
            action = AssistantAction(
                user_id=request.user_id,
                chat_id=chat.id,
                tool_call_id=tool_call_id,
                kind=tool_name,
                summary=proposal.summary[:200],
                plan_json=proposal.plan.model_dump_json(),
                status="proposed",
                created_at=now,
            )
            session.add(action)
            session.flush()
            card.action_id = action.id
            # The card applies only the change it shows, whatever its tool call id.
            turn.items_json = ITEMS.dump_json(items).decode()
    model_name = model.model.model_name
    job = LLMJob(
        user_id=request.user_id,
        feature="spending_chat",
        status=status,
        prompt_version="assistant",
        model=model_name[:80],
        chat_id=request.chat_id,
        input_hash=hashlib.sha256(request.user_text.encode("utf-8")).hexdigest(),
        input_json=chat_input_trace(request.user_text, history_size),
        output_json=chat_output_trace(answer, len(messages)),
        error=error,
        duration_ms=duration_ms,
        created_at=started_at,
        started_at=started_at,
        finished_at=now,
    )
    apply_usage_metadata(
        job,
        usage_metadata(
            usage=usage,
            messages=messages,
            backend=model.backend,
            llm_provider=model.llm_provider,
            model=model_name,
        ),
    )
    session.add(job)
    session.commit()
    log_event(
        logger,
        logging.INFO if status != "failed" else logging.ERROR,
        "assistant_turn_finished",
        chat_id=request.chat_id,
        status=status,
        model=model_name,
        duration_ms=duration_ms,
        usage_input_tokens=job.usage_input_tokens,
        usage_output_tokens=job.usage_output_tokens,
        usage_tool_call_count=job.usage_tool_call_count,
        error=error,
    )
