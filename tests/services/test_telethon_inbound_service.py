from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from app.models.enums import ContentType, TranscriptionStatus
from app.models.client import Client
from app.models.dialog import Dialog
from app.models.message import Message
from app.models.system_event import SystemEvent
from app.services.telethon_inbound import TelethonInboundPayload, TelethonInboundService
from app.services.voice_transcription import VoiceTranscriptionResult


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class FakeClientRepository:
    def __init__(self) -> None:
        self._by_telegram_user_id: dict[int, Client] = {}
        self._next_id = 1

    async def get_by_telegram_user_id(self, telegram_user_id: int) -> Client | None:
        return self._by_telegram_user_id.get(telegram_user_id)

    async def create(
        self,
        *,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        display_name: str,
        last_incoming_at: datetime,
    ) -> Client:
        client = Client(
            id=self._next_id,
            telegram_user_id=telegram_user_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            display_name=display_name,
            last_incoming_at=last_incoming_at,
        )
        self._next_id += 1
        self._by_telegram_user_id[telegram_user_id] = client
        return client

    async def update_from_inbound(
        self,
        client: Client,
        *,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        display_name: str,
        last_incoming_at: datetime,
    ) -> Client:
        client.username = username
        client.first_name = first_name
        client.last_name = last_name
        client.display_name = display_name
        client.last_incoming_at = last_incoming_at
        return client


class FakeDialogRepository:
    def __init__(self) -> None:
        self._by_client_id: dict[int, Dialog] = {}
        self._next_id = 1

    async def get_by_client_id(self, client_id: int) -> Dialog | None:
        return self._by_client_id.get(client_id)

    async def create(
        self,
        *,
        client_id: int,
        last_message_at: datetime,
        last_message_preview: str,
    ) -> Dialog:
        dialog = Dialog(
            id=self._next_id,
            client_id=client_id,
            last_message_at=last_message_at,
            last_message_preview=last_message_preview,
            unread_count=1,
        )
        self._next_id += 1
        self._by_client_id[client_id] = dialog
        return dialog

    async def update_from_inbound(
        self,
        dialog: Dialog,
        *,
        last_message_at: datetime,
        last_message_preview: str,
    ) -> Dialog:
        dialog.last_message_at = last_message_at
        dialog.last_message_preview = last_message_preview
        dialog.unread_count += 1
        return dialog


class FakeMessageRepository:
    def __init__(self) -> None:
        self._by_key: dict[tuple[int, int], Message] = {}
        self._by_id: dict[int, Message] = {}
        self._next_id = 1

    async def get_by_telegram_message_id_and_client_id(
        self,
        *,
        telegram_message_id: int,
        client_id: int,
    ) -> Message | None:
        return self._by_key.get((client_id, telegram_message_id))

    async def create_incoming_text_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        text: str,
        raw_payload: dict,
        received_at: datetime,
    ) -> Message:
        message = Message(
            id=self._next_id,
            client_id=client_id,
            dialog_id=dialog_id,
            telegram_message_id=telegram_message_id,
            content_type=ContentType.TEXT,
            text=text,
            raw_payload=raw_payload,
            received_at=received_at,
        )
        self._next_id += 1
        self._by_key[(client_id, telegram_message_id)] = message
        self._by_id[message.id] = message
        return message

    async def create_incoming_voice_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        raw_payload: dict,
        media_duration_seconds: int | None,
        received_at: datetime,
    ) -> Message:
        message = Message(
            id=self._next_id,
            client_id=client_id,
            dialog_id=dialog_id,
            telegram_message_id=telegram_message_id,
            content_type=ContentType.VOICE,
            raw_payload=raw_payload,
            media_duration_seconds=media_duration_seconds,
            transcription_status=TranscriptionStatus.PENDING,
            received_at=received_at,
        )
        self._next_id += 1
        self._by_key[(client_id, telegram_message_id)] = message
        self._by_id[message.id] = message
        return message

    @property
    def total(self) -> int:
        return len(self._by_key)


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
        system_event = SystemEvent(
            id=len(self.events) + 1,
            event_type=event_type,
            severity=severity,
            message=message,
            payload=payload or {},
        )
        self.events.append(system_event)
        return system_event


class FakeVoiceTranscriptionService:
    def __init__(self) -> None:
        self.calls: list[int] = []

    async def process_incoming_voice_message(
        self,
        *,
        message: Message,
        media_handle,
        client_id: int,
        telegram_message_id: int,
    ) -> VoiceTranscriptionResult:
        self.calls.append(message.id)
        message.media_path = "/tmp/media/voice.ogg"
        message.transcription_status = TranscriptionStatus.DONE
        message.transcription_text = "voice text"
        return VoiceTranscriptionResult(
            status="done",
            message_id=message.id,
            transcription_status=message.transcription_status.value,
            transcription_text=message.transcription_text,
            media_path=message.media_path,
        )


class FakeDraftGenerationService:
    def __init__(self) -> None:
        self.calls: list[int] = []

    async def generate_for_message(self, message: Message) -> None:
        self.calls.append(message.id)


@dataclass
class FakeContainer:
    session: FakeSession
    clients: FakeClientRepository
    dialogs: FakeDialogRepository
    messages: FakeMessageRepository
    system_events: FakeSystemEventRepository
    voice_transcription: FakeVoiceTranscriptionService
    draft_generation: FakeDraftGenerationService


def build_payload(**overrides) -> TelethonInboundPayload:
    base = TelethonInboundPayload(
        telegram_message_id=101,
        telegram_user_id=501,
        chat_id=501,
        is_private=True,
        is_outgoing=False,
        is_service=False,
        has_unsupported_media=False,
        username="client_user",
        first_name="Ivan",
        last_name="Petrenko",
        content_type="text",
        text="  Hello   there \n\n\n how are you? ",
        received_at=datetime(2026, 3, 19, 10, 0, tzinfo=timezone.utc),
        raw_payload={"telegram_message_id": 101, "chat_id": 501},
        media_duration_seconds=None,
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def build_service(container: FakeContainer) -> TelethonInboundService:
    return TelethonInboundService(
        session=container.session,
        client_repository=container.clients,
        dialog_repository=container.dialogs,
        message_repository=container.messages,
        system_event_repository=container.system_events,
        voice_transcription_service=container.voice_transcription,
        draft_generation_service=container.draft_generation,  # type: ignore[arg-type]
    )


@pytest.fixture
def container() -> FakeContainer:
    return FakeContainer(
        session=FakeSession(),
        clients=FakeClientRepository(),
        dialogs=FakeDialogRepository(),
        messages=FakeMessageRepository(),
        system_events=FakeSystemEventRepository(),
        voice_transcription=FakeVoiceTranscriptionService(),
        draft_generation=FakeDraftGenerationService(),
    )


@pytest.mark.asyncio
async def test_valid_incoming_text_creates_client_dialog_and_message(container: FakeContainer) -> None:
    service = build_service(container)

    result = await service.handle(build_payload())

    assert result.status == "saved"
    assert result.client_id == 1
    assert result.dialog_id == 1
    assert result.message_id == 1
    assert container.messages.total == 1
    saved_message = container.messages._by_key[(1, 101)]
    assert saved_message.text == "Hello there\n\nhow are you?"
    assert container.dialogs._by_client_id[1].unread_count == 1
    assert container.system_events.events[-1].event_type == "inbound_message_saved"


@pytest.mark.asyncio
async def test_duplicate_message_is_skipped(container: FakeContainer) -> None:
    service = build_service(container)
    payload = build_payload()

    first_result = await service.handle(payload)
    second_result = await service.handle(payload)

    assert first_result.status == "saved"
    assert second_result.status == "duplicate"
    assert second_result.reason == "duplicate_message"
    assert container.messages.total == 1
    assert container.dialogs._by_client_id[1].unread_count == 1
    assert container.system_events.events[-1].event_type == "inbound_duplicate_skipped"


@pytest.mark.asyncio
async def test_outgoing_message_is_ignored(container: FakeContainer) -> None:
    service = build_service(container)

    result = await service.handle(build_payload(is_outgoing=True))

    assert result.status == "ignored"
    assert result.reason == "outgoing_message"
    assert container.messages.total == 0
    assert container.system_events.events[-1].event_type == "inbound_message_ignored"


@pytest.mark.asyncio
async def test_non_private_message_is_ignored(container: FakeContainer) -> None:
    service = build_service(container)

    result = await service.handle(build_payload(is_private=False, chat_id=-1001))

    assert result.status == "ignored"
    assert result.reason == "non_private_chat"
    assert container.messages.total == 0
    assert container.system_events.events[-1].event_type == "inbound_message_ignored"


@pytest.mark.asyncio
async def test_empty_normalized_text_is_ignored(container: FakeContainer) -> None:
    service = build_service(container)

    result = await service.handle(build_payload(text=" \n \t  "))

    assert result.status == "ignored"
    assert result.reason == "empty_text"
    assert container.messages.total == 0
    assert container.system_events.events[-1].event_type == "inbound_message_ignored"


@pytest.mark.asyncio
async def test_unsupported_media_is_ignored(container: FakeContainer) -> None:
    service = build_service(container)

    result = await service.handle(
        build_payload(content_type="unsupported_media", has_unsupported_media=True)
    )

    assert result.status == "ignored"
    assert result.reason == "unsupported_media"
    assert container.messages.total == 0
    assert container.system_events.events[-1].event_type == "inbound_message_ignored"


@pytest.mark.asyncio
async def test_duplicate_voice_message_is_skipped(container: FakeContainer) -> None:
    service = build_service(container)
    payload = build_payload(
        telegram_message_id=202,
        content_type="voice",
        text=None,
        media_duration_seconds=4,
        media_handle=object(),
        raw_payload={"telegram_message_id": 202, "chat_id": 501, "content_type": "voice"},
    )

    first_result = await service.handle(payload)
    second_result = await service.handle(payload)

    assert first_result.status == "done"
    assert second_result.status == "duplicate"
    assert second_result.reason == "duplicate_message"
    assert container.messages.total == 1
    assert container.voice_transcription.calls == [1]
    assert container.system_events.events[-1].event_type == "inbound_duplicate_skipped"


@pytest.mark.asyncio
async def test_duplicate_inbound_does_not_trigger_duplicate_draft_generation(
    container: FakeContainer,
) -> None:
    service = build_service(container)
    payload = build_payload()

    first_result = await service.handle(payload)
    second_result = await service.handle(payload)

    assert first_result.status == "saved"
    assert second_result.status == "duplicate"
    assert container.draft_generation.calls == [1]
