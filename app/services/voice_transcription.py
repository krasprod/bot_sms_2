from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ai.transcription import (
    OpenAITranscriptionService,
    TranscriptionConfigurationError,
    TranscriptionError,
)
from app.logging import get_logger
from app.media import LocalVoiceMediaStorage, MediaStorageError, prepare_audio_for_transcription
from app.models.enums import ContentType, TranscriptionStatus
from app.models.message import Message
from app.repositories.message import MessageRepository
from app.repositories.system_event import SystemEventRepository
from app.services.draft_generation import DraftGenerationService


logger = get_logger(__name__)


@dataclass(slots=True)
class VoiceTranscriptionResult:
    status: str
    reason: str | None = None
    message_id: int | None = None
    transcription_status: str | None = None
    transcription_text: str | None = None
    media_path: str | None = None


class VoiceTranscriptionService:
    def __init__(
        self,
        *,
        session: Any,
        message_repository: MessageRepository,
        system_event_repository: SystemEventRepository,
        transcription_service: OpenAITranscriptionService,
        media_storage: LocalVoiceMediaStorage | None = None,
        draft_generation_service: DraftGenerationService | None = None,
    ) -> None:
        self.session = session
        self.message_repository = message_repository
        self.system_event_repository = system_event_repository
        self.transcription_service = transcription_service
        self.media_storage = media_storage
        self.draft_generation_service = draft_generation_service

    async def process_incoming_voice_message(
        self,
        *,
        message: Message,
        media_handle: Any,
        client_id: int,
        telegram_message_id: int,
    ) -> VoiceTranscriptionResult:
        await self.system_event_repository.create(
            event_type="voice_message_saved",
            severity="info",
            message="Incoming voice message saved from Telethon.",
            payload={
                "message_id": message.id,
                "client_id": client_id,
                "telegram_message_id": telegram_message_id,
            },
        )

        if self.media_storage is None:
            await self.message_repository.update_transcription(
                message,
                transcription_status=TranscriptionStatus.FAILED,
                transcription_text=None,
            )
            await self.system_event_repository.create(
                event_type="voice_download_failed",
                severity="error",
                message="Voice media storage is not configured.",
                payload={"message_id": message.id},
            )
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="failed",
                reason="download_not_configured",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
                media_path=message.media_path,
            )

        try:
            stored_path = await self.media_storage.store_voice(
                media_handle=media_handle,
                client_id=client_id,
                telegram_message_id=telegram_message_id,
            )
        except MediaStorageError as exc:
            logger.exception(
                "voice media download failed",
                extra={"message_id": message.id, "telegram_message_id": telegram_message_id},
            )
            await self.message_repository.update_transcription(
                message,
                transcription_status=TranscriptionStatus.FAILED,
                transcription_text=None,
            )
            await self.system_event_repository.create(
                event_type="voice_download_failed",
                severity="error",
                message="Failed to download incoming voice media.",
                payload={
                    "message_id": message.id,
                    "telegram_message_id": telegram_message_id,
                    "error": str(exc),
                },
            )
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="failed",
                reason="download_failed",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
                media_path=message.media_path,
            )

        await self.message_repository.update_media_path(message, media_path=stored_path)
        return await self.transcribe_message(message=message, retry=False)

    async def transcribe_message_by_id(
        self,
        message_id: int,
        *,
        retry: bool,
    ) -> VoiceTranscriptionResult:
        message = await self.message_repository.get_by_id(message_id)
        if message is None:
            return VoiceTranscriptionResult(status="error", reason="message_not_found")
        return await self.transcribe_message(message=message, retry=retry)

    async def transcribe_message(
        self,
        *,
        message: Message,
        retry: bool,
    ) -> VoiceTranscriptionResult:
        if message.content_type != ContentType.VOICE:
            return VoiceTranscriptionResult(
                status="error",
                reason="not_voice_message",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
            )

        if retry:
            logger.info("voice transcription retry requested", extra={"message_id": message.id})
            await self.system_event_repository.create(
                event_type="voice_transcription_retry_requested",
                severity="info",
                message="Voice transcription retry requested.",
                payload={"message_id": message.id},
            )

        if (
            message.transcription_status == TranscriptionStatus.DONE
            and message.transcription_text
        ):
            logger.info("voice transcription already completed", extra={"message_id": message.id})
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="blocked",
                reason="already_transcribed",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
                transcription_text=message.transcription_text,
                media_path=message.media_path,
            )

        if not message.media_path:
            await self.message_repository.update_transcription(
                message,
                transcription_status=TranscriptionStatus.FAILED,
                transcription_text=None,
            )
            await self.system_event_repository.create(
                event_type="voice_transcription_failed",
                severity="error",
                message="Voice transcription failed: media_path is missing.",
                payload={"message_id": message.id, "reason": "missing_media_path"},
            )
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="failed",
                reason="missing_media_path",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
            )

        if not Path(message.media_path).is_file():
            await self.message_repository.update_transcription(
                message,
                transcription_status=TranscriptionStatus.FAILED,
                transcription_text=None,
            )
            await self.system_event_repository.create(
                event_type="voice_transcription_failed",
                severity="error",
                message="Voice transcription failed: media file does not exist.",
                payload={
                    "message_id": message.id,
                    "reason": "missing_media_file",
                    "media_path": message.media_path,
                },
            )
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="failed",
                reason="missing_media_file",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
                media_path=message.media_path,
            )

        logger.info("voice transcription started", extra={"message_id": message.id})
        await self.message_repository.update_transcription(
            message,
            transcription_status=TranscriptionStatus.PENDING,
            transcription_text=None,
        )
        await self.system_event_repository.create(
            event_type="voice_transcription_started",
            severity="info",
            message="Voice transcription started.",
            payload={"message_id": message.id, "media_path": message.media_path},
        )

        try:
            prepared_path = prepare_audio_for_transcription(message.media_path)
            transcription_text = await self.transcription_service.transcribe_file(prepared_path)
        except (TranscriptionError, TranscriptionConfigurationError) as exc:
            logger.exception("voice transcription failed", extra={"message_id": message.id})
            await self.message_repository.update_transcription(
                message,
                transcription_status=TranscriptionStatus.FAILED,
                transcription_text=None,
            )
            await self.system_event_repository.create(
                event_type="voice_transcription_failed",
                severity="error",
                message="Voice transcription failed.",
                payload={"message_id": message.id, "error": str(exc)},
            )
            await self.session.commit()
            return VoiceTranscriptionResult(
                status="failed",
                reason="transcription_failed",
                message_id=message.id,
                transcription_status=message.transcription_status.value,
                media_path=message.media_path,
            )

        await self.message_repository.update_transcription(
            message,
            transcription_status=TranscriptionStatus.DONE,
            transcription_text=transcription_text,
        )
        await self.system_event_repository.create(
            event_type="voice_transcription_succeeded",
            severity="info",
            message="Voice transcription succeeded.",
            payload={"message_id": message.id},
        )
        await self.session.commit()

        if self.draft_generation_service is not None:
            await self.draft_generation_service.generate_for_message(message)

        return VoiceTranscriptionResult(
            status="done",
            message_id=message.id,
            transcription_status=message.transcription_status.value,
            transcription_text=message.transcription_text,
            media_path=message.media_path,
        )
