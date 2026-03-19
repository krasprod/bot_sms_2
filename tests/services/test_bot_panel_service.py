from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from app.models.client import Client
from app.models.dialog import Dialog
from app.models.draft import Draft
from app.models.enums import (
    ContentType,
    DraftStatus,
    MessageDirection,
    MessageSource,
    SenderType,
    TranscriptionStatus,
)
from app.models.message import Message
from app.models.system_event import SystemEvent
from app.services.bot_panel import BotAccessService, BotDraftService
from app.services.draft_presentation import DraftPresentationService


class FakeSession:
    def __init__(self) -> None:
        self.events: list[SystemEvent] = []
        self.commits = 0

    def add(self, instance: SystemEvent) -> None:
        self.events.append(instance)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1


class FakeAsyncSessionContext:
    def __init__(self, session: FakeSession) -> None:
        self.session = session

    async def __aenter__(self) -> FakeSession:
        return self.session

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class FakeClientRepository:
    def __init__(self, clients: list[Client]) -> None:
        self.clients = clients

    async def list_recent(self, *, limit: int = 10) -> list[Client]:
        return self.clients[:limit]


class FakeDialogRepository:
    def __init__(self, dialogs: list[Dialog]) -> None:
        self.dialogs = {dialog.id: dialog for dialog in dialogs}

    async def get_by_id(self, dialog_id: int) -> Dialog | None:
        return self.dialogs.get(dialog_id)

    async def update_active_draft(self, dialog: Dialog, *, active_draft_id: int | None) -> Dialog:
        dialog.active_draft_id = active_draft_id
        return dialog


class FakeDraftRepository:
    def __init__(self, drafts: list[Draft]) -> None:
        self.drafts = {draft.id: draft for draft in drafts}

    async def get_by_id_with_details(self, draft_id: int) -> Draft | None:
        return self.drafts.get(draft_id)

    async def list_active(self, *, limit: int = 10) -> list[Draft]:
        items = [
            draft
            for draft in self.drafts.values()
            if draft.status in {DraftStatus.NEW, DraftStatus.SELECTED, DraftStatus.FAILED}
        ]
        return items[:limit]

    async def list_recent(self, *, limit: int = 10) -> list[Draft]:
        return list(self.drafts.values())[:limit]

    async def select_variant(
        self,
        draft: Draft,
        *,
        variant_number: int,
        selected_text: str,
    ) -> Draft:
        draft.selected_variant_number = variant_number
        draft.selected_variant_text = selected_text
        draft.manual_override_text = None
        if draft.status == DraftStatus.NEW:
            draft.status = DraftStatus.SELECTED
        return draft

    async def save_manual_text(self, draft: Draft, *, manual_text: str) -> Draft:
        draft.manual_override_text = manual_text
        draft.selected_variant_number = None
        draft.selected_variant_text = manual_text
        draft.status = DraftStatus.SELECTED
        return draft

    async def cancel(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.CANCELLED
        return draft


class FakeMessageRepository:
    def __init__(self, messages: list[Message]) -> None:
        self.messages = messages

    async def list_recent_by_dialog_id(self, *, dialog_id: int, limit: int = 20) -> list[Message]:
        return [message for message in self.messages if message.dialog_id == dialog_id][:limit]


class FakeSystemEventRepository:
    def __init__(self) -> None:
        self.events: list[SystemEvent] = []

    async def create(
        self,
        *,
        event_type: str,
        severity: str,
        message: str,
        payload: dict | None = None,
    ) -> SystemEvent:
        event = SystemEvent(
            id=len(self.events) + 1,
            event_type=event_type,
            severity=severity,
            message=message,
            payload=payload or {},
        )
        self.events.append(event)
        return event


class FakeMessageEvent:
    def __init__(self, user_id: int) -> None:
        self.from_user = type("User", (), {"id": user_id})()
        self.answers: list[str] = []

    async def answer(self, text: str) -> None:
        self.answers.append(text)


def build_message(
    *,
    message_id: int,
    dialog_id: int = 1,
    direction: MessageDirection = MessageDirection.INCOMING,
    sender_type: SenderType = SenderType.CLIENT,
    content_type: ContentType = ContentType.TEXT,
    text: str | None = "Hello",
    transcription_status: TranscriptionStatus = TranscriptionStatus.NOT_NEEDED,
    transcription_text: str | None = None,
) -> Message:
    timestamp = datetime(2026, 3, 19, 11, 0, tzinfo=timezone.utc)
    return Message(
        id=message_id,
        client_id=1,
        dialog_id=dialog_id,
        telegram_message_id=1000 + message_id,
        direction=direction,
        sender_type=sender_type,
        content_type=content_type,
        source=MessageSource.TELETHON,
        text=text,
        transcription_status=transcription_status,
        transcription_text=transcription_text,
        received_at=timestamp,
        created_at=timestamp,
    )


def build_draft(
    *,
    status: DraftStatus = DraftStatus.NEW,
    variant_1: str | None = "Первый вариант",
    variant_2: str | None = "Второй вариант",
    variant_3: str | None = "Третий вариант",
) -> Draft:
    client = Client(id=1, telegram_user_id=501, display_name="Ivan Petrenko", username="ivan")
    based_on_message = build_message(message_id=1)
    draft = Draft(
        id=1,
        client_id=1,
        dialog_id=1,
        based_on_message_id=1,
        status=status,
        variant_1=variant_1,
        variant_2=variant_2,
        variant_3=variant_3,
    )
    draft.client = client
    draft.based_on_message = based_on_message
    return draft


@dataclass
class Container:
    session: FakeSession
    clients: FakeClientRepository
    dialogs: FakeDialogRepository
    drafts: FakeDraftRepository
    messages: FakeMessageRepository
    events: FakeSystemEventRepository


def build_service(container: Container) -> BotDraftService:
    return BotDraftService(
        session=container.session,
        client_repository=container.clients,  # type: ignore[arg-type]
        dialog_repository=container.dialogs,  # type: ignore[arg-type]
        draft_repository=container.drafts,  # type: ignore[arg-type]
        message_repository=container.messages,  # type: ignore[arg-type]
        system_event_repository=container.events,  # type: ignore[arg-type]
    )


def build_container(
    *,
    draft: Draft | None = None,
    messages: list[Message] | None = None,
) -> Container:
    draft = draft or build_draft()
    dialog = Dialog(id=1, client_id=1, active_draft_id=draft.id)
    return Container(
        session=FakeSession(),
        clients=FakeClientRepository([draft.client]),
        dialogs=FakeDialogRepository([dialog]),
        drafts=FakeDraftRepository([draft]),
        messages=FakeMessageRepository(messages or [draft.based_on_message]),
        events=FakeSystemEventRepository(),
    )


@pytest.mark.asyncio
async def test_selecting_variant_updates_selected_fields() -> None:
    container = build_container()
    service = build_service(container)

    result = await service.select_variant(1, 2)

    assert result.status == "selected"
    assert result.draft is not None
    assert result.draft.selected_variant_number == 2
    assert result.draft.selected_variant_text == "Второй вариант"
    assert result.draft.status == DraftStatus.SELECTED
    assert container.events.events[-1].event_type == "draft_selected"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [DraftStatus.OBSOLETE, DraftStatus.SENT, DraftStatus.CANCELLED])
async def test_selecting_variant_on_terminal_states_is_blocked(status: DraftStatus) -> None:
    container = build_container(draft=build_draft(status=status))
    service = build_service(container)

    result = await service.select_variant(1, 1)

    assert result.status == "blocked"
    assert result.reason == "draft_not_selectable"


@pytest.mark.asyncio
async def test_manual_text_flow_saves_override_and_selected_text() -> None:
    container = build_container()
    service = build_service(container)

    result = await service.save_manual_text(1, "  Напишу вручную  ")

    assert result.status == "saved"
    assert result.draft is not None
    assert result.draft.manual_override_text == "Напишу вручную"
    assert result.draft.selected_variant_number is None
    assert result.draft.selected_variant_text == "Напишу вручную"
    assert container.events.events[-1].event_type == "manual_text_saved"


@pytest.mark.asyncio
async def test_sent_draft_cannot_be_mutated_by_manual_text_again() -> None:
    container = build_container(draft=build_draft(status=DraftStatus.SENT))
    service = build_service(container)

    result = await service.save_manual_text(1, "Новый текст")

    assert result.status == "blocked"
    assert result.reason == "draft_not_editable"


def test_history_rendering_handles_text_and_voice_messages() -> None:
    draft = build_draft()
    presentation = DraftPresentationService()
    history_messages = [
        build_message(message_id=1, text="Здравствуйте"),
        build_message(
            message_id=2,
            content_type=ContentType.VOICE,
            text=None,
            transcription_status=TranscriptionStatus.DONE,
            transcription_text="Подскажите цену",
        ),
        build_message(
            message_id=3,
            direction=MessageDirection.INCOMING,
            sender_type=SenderType.CLIENT,
            content_type=ContentType.VOICE,
            text=None,
            transcription_status=TranscriptionStatus.FAILED,
            transcription_text=None,
        ),
    ]

    rendered = presentation.format_history(draft, history_messages)

    assert "Здравствуйте" in rendered
    assert "Подскажите цену" in rendered
    assert "voice without transcription" in rendered


@pytest.mark.asyncio
async def test_access_control_blocks_non_owner() -> None:
    session = FakeSession()
    service = BotAccessService(
        session_factory=lambda: FakeAsyncSessionContext(session),
        owner_telegram_id=999,
    )
    message = FakeMessageEvent(user_id=111)

    allowed = await service.ensure_message_access(message)

    assert allowed is False
    assert message.answers == ["Access denied"]
    assert session.events[-1].event_type == "bot_access_denied"
