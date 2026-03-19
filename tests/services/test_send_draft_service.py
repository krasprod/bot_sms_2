from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from app.models.audit_log import AuditLog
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
from app.services.draft_send import SendDraftService
from app.telethon_client.sender import TelethonSendConfigurationError, TelethonSendResult


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakeDraftRepository:
    def __init__(self, draft: Draft) -> None:
        self.draft = draft

    async def get_by_id_for_update(self, draft_id: int) -> Draft | None:
        if self.draft.id != draft_id:
            return None
        return self.draft

    async def mark_sent(
        self,
        draft: Draft,
        *,
        sent_message_id: int,
        sent_at: datetime,
    ) -> Draft:
        draft.status = DraftStatus.SENT
        draft.sent_message_id = sent_message_id
        draft.sent_at = sent_at
        return draft

    async def mark_send_failed(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.SEND_FAILED
        return draft


class FakeDialogRepository:
    def __init__(self, dialog: Dialog) -> None:
        self.dialog = dialog

    async def get_by_id(self, dialog_id: int) -> Dialog | None:
        if self.dialog.id != dialog_id:
            return None
        return self.dialog

    async def update_active_draft(self, dialog: Dialog, *, active_draft_id: int | None) -> Dialog:
        dialog.active_draft_id = active_draft_id
        return dialog


class FakeMessageRepository:
    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def create_outgoing_text_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        text: str,
        source: MessageSource,
        raw_payload: dict,
        sent_at: datetime,
    ) -> Message:
        message = Message(
            id=len(self.messages) + 1,
            client_id=client_id,
            dialog_id=dialog_id,
            telegram_message_id=telegram_message_id,
            direction=MessageDirection.OUTGOING,
            sender_type=SenderType.OWNER,
            content_type=ContentType.TEXT,
            source=source,
            text=text,
            raw_payload=raw_payload,
            transcription_status=TranscriptionStatus.NOT_NEEDED,
            sent_at=sent_at,
        )
        self.messages.append(message)
        return message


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


class FakeAuditLogRepository:
    def __init__(self) -> None:
        self.logs: list[AuditLog] = []

    async def create(
        self,
        *,
        entity_type: str,
        entity_id: int,
        action: str,
        payload: dict | None = None,
    ) -> AuditLog:
        log = AuditLog(
            id=len(self.logs) + 1,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            payload=payload or {},
        )
        self.logs.append(log)
        return log


class FakeTelethonSendService:
    def __init__(
        self,
        *,
        result: TelethonSendResult | None = None,
        error: Exception | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[int, str]] = []

    async def send_text(self, *, telegram_user_id: int, text: str) -> TelethonSendResult:
        self.calls.append((telegram_user_id, text))
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


@dataclass
class Container:
    session: FakeSession
    drafts: FakeDraftRepository
    dialogs: FakeDialogRepository
    messages: FakeMessageRepository
    events: FakeSystemEventRepository
    audit_logs: FakeAuditLogRepository
    sender: FakeTelethonSendService


def build_draft(
    *,
    status: DraftStatus = DraftStatus.SELECTED,
    selected_variant_text: str | None = "Готовый ответ",
    manual_override_text: str | None = None,
) -> Draft:
    client = Client(id=1, telegram_user_id=501, display_name="Ivan Petrenko", username="ivan")
    based_on_message = Message(
        id=1,
        client_id=1,
        dialog_id=1,
        telegram_message_id=100,
        direction=MessageDirection.INCOMING,
        sender_type=SenderType.CLIENT,
        content_type=ContentType.TEXT,
        source=MessageSource.TELETHON,
        text="Есть ли запись?",
        transcription_status=TranscriptionStatus.NOT_NEEDED,
    )
    draft = Draft(
        id=1,
        client_id=1,
        dialog_id=1,
        based_on_message_id=1,
        status=status,
        selected_variant_number=1 if selected_variant_text and not manual_override_text else None,
        selected_variant_text=selected_variant_text,
        manual_override_text=manual_override_text,
    )
    draft.client = client
    draft.based_on_message = based_on_message
    return draft


def build_container(
    *,
    draft: Draft | None = None,
    sender_error: Exception | None = None,
) -> Container:
    draft = draft or build_draft()
    dialog = Dialog(id=1, client_id=1, active_draft_id=draft.id)
    sender = FakeTelethonSendService(
        result=TelethonSendResult(
            telegram_message_id=2001,
            sent_text=draft.selected_variant_text or draft.manual_override_text or "",
            sent_at=datetime(2026, 3, 19, 12, 0, tzinfo=timezone.utc),
            raw_payload={"telegram_message_id": 2001},
        ),
        error=sender_error,
    )
    return Container(
        session=FakeSession(),
        drafts=FakeDraftRepository(draft),
        dialogs=FakeDialogRepository(dialog),
        messages=FakeMessageRepository(),
        events=FakeSystemEventRepository(),
        audit_logs=FakeAuditLogRepository(),
        sender=sender,
    )


def build_service(container: Container) -> SendDraftService:
    return SendDraftService(
        session=container.session,
        draft_repository=container.drafts,  # type: ignore[arg-type]
        dialog_repository=container.dialogs,  # type: ignore[arg-type]
        message_repository=container.messages,  # type: ignore[arg-type]
        system_event_repository=container.events,  # type: ignore[arg-type]
        audit_log_repository=container.audit_logs,  # type: ignore[arg-type]
        telethon_send_service=container.sender,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_sending_selected_ai_variant_creates_outgoing_message_and_marks_draft_sent() -> None:
    container = build_container()
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert result.outgoing_message_id == 1
    assert container.drafts.draft.status == DraftStatus.SENT
    assert container.messages.messages[0].source == MessageSource.AI_GENERATED
    assert container.events.events[0].event_type == "draft_send_started"
    assert container.events.events[1].event_type == "draft_sent"


@pytest.mark.asyncio
async def test_sending_manual_text_creates_outgoing_message_with_bot_manual_source() -> None:
    draft = build_draft(
        status=DraftStatus.SELECTED,
        selected_variant_text="Мой ручной ответ",
        manual_override_text="Мой ручной ответ",
    )
    container = build_container(draft=draft)
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert container.messages.messages[0].source == MessageSource.BOT_MANUAL
    assert container.messages.messages[0].text == "Мой ручной ответ"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,reason", [
    (DraftStatus.SENT, "already_sent"),
    (DraftStatus.OBSOLETE, "draft_obsolete"),
    (DraftStatus.CANCELLED, "draft_cancelled"),
])
async def test_sending_blocked_for_terminal_draft_states(status: DraftStatus, reason: str) -> None:
    container = build_container(draft=build_draft(status=status))
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "blocked"
    assert result.reason == reason
    assert len(container.messages.messages) == 0


@pytest.mark.asyncio
async def test_failed_draft_with_manual_text_can_be_sent() -> None:
    draft = build_draft(
        status=DraftStatus.FAILED,
        selected_variant_text="Отправляю вручную",
        manual_override_text="Отправляю вручную",
    )
    container = build_container(draft=draft)
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert container.messages.messages[0].source == MessageSource.BOT_MANUAL


@pytest.mark.asyncio
async def test_send_failed_draft_can_be_retried_successfully() -> None:
    draft = build_draft(
        status=DraftStatus.SEND_FAILED,
        selected_variant_text="Повторная отправка",
        manual_override_text="Повторная отправка",
    )
    container = build_container(draft=draft)
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert container.drafts.draft.status == DraftStatus.SENT
    assert len(container.messages.messages) == 1


@pytest.mark.asyncio
async def test_send_failure_marks_draft_send_failed_and_does_not_create_outgoing_message() -> None:
    container = build_container(
        sender_error=TelethonSendConfigurationError("TELEGRAM_API_ID is not configured.")
    )
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "failed"
    assert container.drafts.draft.status == DraftStatus.SEND_FAILED
    assert len(container.messages.messages) == 0
    assert container.events.events[-1].event_type == "draft_send_failed"


@pytest.mark.asyncio
async def test_duplicate_send_action_does_not_create_two_outgoing_messages() -> None:
    container = build_container()
    service = build_service(container)

    first = await service.send_draft(1)
    second = await service.send_draft(1)

    assert first.status == "sent"
    assert second.status == "blocked"
    assert second.reason == "already_sent"
    assert len(container.messages.messages) == 1
    assert container.events.events[-1].event_type == "duplicate_send_blocked"


@pytest.mark.asyncio
async def test_successful_send_writes_audit_log() -> None:
    container = build_container()
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert len(container.audit_logs.logs) == 1
    assert container.audit_logs.logs[0].action == "sent_to_client"


@pytest.mark.asyncio
async def test_successful_send_clears_active_draft_id_when_appropriate() -> None:
    container = build_container()
    service = build_service(container)

    result = await service.send_draft(1)

    assert result.status == "sent"
    assert container.dialogs.dialog.active_draft_id is None
