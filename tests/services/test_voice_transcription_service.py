from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from app.ai.transcription import TranscriptionConfigurationError, TranscriptionError
from app.models.enums import ContentType, TranscriptionStatus
from app.models.message import Message
from app.models.system_event import SystemEvent
from app.services.voice_transcription import VoiceTranscriptionService


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakeMessageRepository:
    def __init__(self) -> None:
        self.messages: dict[int, Message] = {}

    async def get_by_id(self, message_id: int) -> Message | None:
        return self.messages.get(message_id)

    async def update_media_path(self, message: Message, *, media_path: str | None) -> Message:
        message.media_path = media_path
        return message

    async def update_transcription(
        self,
        message: Message,
        *,
        transcription_status: TranscriptionStatus,
        transcription_text: str | None,
    ) -> Message:
        message.transcription_status = transcription_status
        message.transcription_text = transcription_text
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


class FakeMediaStorage:
    def __init__(self, stored_path: str | None = None, error: Exception | None = None) -> None:
        self.stored_path = stored_path
        self.error = error

    async def store_voice(self, *, media_handle, client_id: int, telegram_message_id: int) -> str:
        if self.error is not None:
            raise self.error
        assert self.stored_path is not None
        return self.stored_path


class FakeTranscriptionService:
    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls: list[str] = []

    async def transcribe_file(self, file_path: str) -> str:
        self.calls.append(file_path)
        if self.error is not None:
            raise self.error
        assert self.text is not None
        return self.text


class FakeDraftGenerationService:
    def __init__(self) -> None:
        self.calls: list[int] = []

    async def generate_for_message(self, message: Message) -> None:
        self.calls.append(message.id)


def build_voice_message(message_id: int, media_path: str | None = None) -> Message:
    return Message(
        id=message_id,
        client_id=1,
        dialog_id=1,
        telegram_message_id=100 + message_id,
        content_type=ContentType.VOICE,
        transcription_status=TranscriptionStatus.PENDING,
        media_path=media_path,
    )


@dataclass
class Container:
    session: FakeSession
    messages: FakeMessageRepository
    events: FakeSystemEventRepository


def build_service(
    container: Container,
    *,
    transcription_service: FakeTranscriptionService,
    media_storage: FakeMediaStorage | None = None,
    draft_generation_service: FakeDraftGenerationService | None = None,
) -> VoiceTranscriptionService:
    return VoiceTranscriptionService(
        session=container.session,
        message_repository=container.messages,  # type: ignore[arg-type]
        system_event_repository=container.events,  # type: ignore[arg-type]
        transcription_service=transcription_service,  # type: ignore[arg-type]
        media_storage=media_storage,  # type: ignore[arg-type]
        draft_generation_service=draft_generation_service,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_valid_voice_message_persists_pending_to_done() -> None:
    with TemporaryDirectory() as temp_dir:
        stored_path = Path(temp_dir) / "voice.ogg"
        stored_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1)
        container.messages.messages[1] = message

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(text="transcribed voice"),
            media_storage=FakeMediaStorage(stored_path=str(stored_path)),
        )

        result = await service.process_incoming_voice_message(
            message=message,
            media_handle=object(),
            client_id=1,
            telegram_message_id=101,
        )

        assert result.status == "done"
        assert message.media_path == str(stored_path)
        assert message.transcription_status == TranscriptionStatus.DONE
        assert message.transcription_text == "transcribed voice"
        assert [event.event_type for event in container.events.events][-3:] == [
            "voice_message_saved",
            "voice_transcription_started",
            "voice_transcription_succeeded",
        ]


@pytest.mark.asyncio
async def test_successful_transcription_triggers_draft_generation() -> None:
    with TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "voice.ogg"
        media_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1, media_path=str(media_path))
        container.messages.messages[1] = message
        draft_generation_service = FakeDraftGenerationService()

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(text="trigger draft"),
            draft_generation_service=draft_generation_service,
        )

        result = await service.transcribe_message_by_id(1, retry=False)

        assert result.status == "done"
        assert draft_generation_service.calls == [1]


@pytest.mark.asyncio
async def test_voice_transcription_failure_sets_failed() -> None:
    with TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "voice.ogg"
        media_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1, media_path=str(media_path))
        container.messages.messages[1] = message

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(
                error=TranscriptionError("broken transcript")
            ),
        )

        result = await service.transcribe_message_by_id(1, retry=False)

        assert result.status == "failed"
        assert result.reason == "transcription_failed"
        assert message.transcription_status == TranscriptionStatus.FAILED
        assert message.transcription_text is None
        assert container.events.events[-1].event_type == "voice_transcription_failed"


@pytest.mark.asyncio
async def test_retry_transcription_works_for_existing_voice_message() -> None:
    with TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "voice.ogg"
        media_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1, media_path=str(media_path))
        message.transcription_status = TranscriptionStatus.FAILED
        container.messages.messages[1] = message

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(text="retry transcript"),
        )

        result = await service.transcribe_message_by_id(1, retry=True)

        assert result.status == "done"
        assert message.transcription_status == TranscriptionStatus.DONE
        assert message.transcription_text == "retry transcript"
        assert container.events.events[0].event_type == "voice_transcription_retry_requested"


@pytest.mark.asyncio
async def test_retry_transcription_on_already_done_message_is_blocked_gracefully() -> None:
    with TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "voice.ogg"
        media_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1, media_path=str(media_path))
        message.transcription_status = TranscriptionStatus.DONE
        message.transcription_text = "already transcribed"
        container.messages.messages[1] = message

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(text="unused"),
        )

        result = await service.transcribe_message_by_id(1, retry=True)

        assert result.status == "blocked"
        assert result.reason == "already_transcribed"
        assert message.transcription_text == "already transcribed"
        assert container.events.events[0].event_type == "voice_transcription_retry_requested"


@pytest.mark.asyncio
async def test_missing_media_path_is_handled_gracefully() -> None:
    container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
    message = build_voice_message(1, media_path=None)
    message.transcription_status = TranscriptionStatus.FAILED
    container.messages.messages[1] = message

    service = build_service(
        container,
        transcription_service=FakeTranscriptionService(text="unused"),
    )

    result = await service.transcribe_message_by_id(1, retry=True)

    assert result.status == "failed"
    assert result.reason == "missing_media_path"
    assert message.transcription_status == TranscriptionStatus.FAILED
    assert container.events.events[-1].event_type == "voice_transcription_failed"


@pytest.mark.asyncio
async def test_missing_transcription_env_is_handled_gracefully() -> None:
    with TemporaryDirectory() as temp_dir:
        media_path = Path(temp_dir) / "voice.ogg"
        media_path.write_bytes(b"voice")

        container = Container(FakeSession(), FakeMessageRepository(), FakeSystemEventRepository())
        message = build_voice_message(1, media_path=str(media_path))
        container.messages.messages[1] = message

        service = build_service(
            container,
            transcription_service=FakeTranscriptionService(
                error=TranscriptionConfigurationError("OPENAI_API_KEY is not configured.")
            ),
        )

        result = await service.transcribe_message_by_id(1, retry=False)

        assert result.status == "failed"
        assert result.reason == "transcription_failed"
        assert message.transcription_status == TranscriptionStatus.FAILED
        assert container.events.events[-1].event_type == "voice_transcription_failed"
