from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.logging import get_logger
from app.models.client import Client
from app.models.dialog import Dialog
from app.models.message import Message
from app.repositories.client import ClientRepository
from app.repositories.dialog import DialogRepository
from app.repositories.message import MessageRepository
from app.repositories.system_event import SystemEventRepository
from app.services.draft_generation import DraftGenerationService
from app.services.voice_transcription import VoiceTranscriptionService
from app.utils.text import normalize_message_text


logger = get_logger(__name__)


@dataclass(slots=True)
class TelethonInboundPayload:
    telegram_message_id: int
    telegram_user_id: int | None
    chat_id: int | None
    is_private: bool
    is_outgoing: bool
    is_service: bool
    has_unsupported_media: bool
    username: str | None
    first_name: str | None
    last_name: str | None
    content_type: str
    text: str | None
    received_at: datetime | None
    raw_payload: dict[str, Any]
    media_duration_seconds: int | None
    media_handle: Any | None = None


@dataclass(slots=True)
class TelethonInboundResult:
    status: str
    reason: str | None = None
    client_id: int | None = None
    dialog_id: int | None = None
    message_id: int | None = None


class TelethonInboundService:
    def __init__(
        self,
        *,
        session: Any,
        client_repository: ClientRepository,
        dialog_repository: DialogRepository,
        message_repository: MessageRepository,
        system_event_repository: SystemEventRepository,
        voice_transcription_service: VoiceTranscriptionService | None = None,
        draft_generation_service: DraftGenerationService | None = None,
    ) -> None:
        self.session = session
        self.client_repository = client_repository
        self.dialog_repository = dialog_repository
        self.message_repository = message_repository
        self.system_event_repository = system_event_repository
        self.voice_transcription_service = voice_transcription_service
        self.draft_generation_service = draft_generation_service

    async def handle(self, payload: TelethonInboundPayload) -> TelethonInboundResult:
        ignore_reason = self._get_ignore_reason(payload)
        if ignore_reason is not None:
            return await self._ignore(payload=payload, reason=ignore_reason)

        normalized_text = normalize_message_text(payload.text or "")
        if payload.content_type == "text" and not normalized_text:
            return await self._ignore(payload=payload, reason="empty_text")

        received_at = payload.received_at or datetime.now(timezone.utc)

        logger.info(
            "incoming message received",
            extra={
                "telegram_message_id": payload.telegram_message_id,
                "telegram_user_id": payload.telegram_user_id,
                "content_type": payload.content_type,
            },
        )

        existing_client = await self.client_repository.get_by_telegram_user_id(
            payload.telegram_user_id  # type: ignore[arg-type]
        )
        if existing_client is not None:
            duplicate = await self.message_repository.get_by_telegram_message_id_and_client_id(
                telegram_message_id=payload.telegram_message_id,
                client_id=existing_client.id,
            )
            if duplicate is not None:
                return await self._duplicate(payload=payload, client=existing_client, message=duplicate)

        display_name = self._build_display_name(
            telegram_user_id=payload.telegram_user_id,  # type: ignore[arg-type]
            username=payload.username,
            first_name=payload.first_name,
            last_name=payload.last_name,
        )

        client, client_created = await self._upsert_client(
            existing_client=existing_client,
            telegram_user_id=payload.telegram_user_id,  # type: ignore[arg-type]
            username=payload.username,
            first_name=payload.first_name,
            last_name=payload.last_name,
            display_name=display_name,
            received_at=received_at,
        )
        logger.info(
            "client persisted for inbound message",
            extra={
                "client_id": client.id,
                "telegram_user_id": client.telegram_user_id,
                "action": "created" if client_created else "updated",
            },
        )

        dialog, dialog_created = await self._upsert_dialog(
            client_id=client.id,
            last_message_at=received_at,
            last_message_preview=normalized_text if payload.content_type == "text" else "[Voice message]",
        )
        logger.info(
            "dialog persisted for inbound message",
            extra={
                "dialog_id": dialog.id,
                "client_id": client.id,
                "action": "created" if dialog_created else "updated",
            },
        )

        try:
            if payload.content_type == "voice":
                message = await self.message_repository.create_incoming_voice_message(
                    client_id=client.id,
                    dialog_id=dialog.id,
                    telegram_message_id=payload.telegram_message_id,
                    raw_payload=payload.raw_payload,
                    media_duration_seconds=payload.media_duration_seconds,
                    received_at=received_at,
                )
                logger.info(
                    "voice message persisted",
                    extra={
                        "message_id": message.id,
                        "dialog_id": dialog.id,
                        "client_id": client.id,
                        "telegram_message_id": payload.telegram_message_id,
                    },
                )
                voice_result = await self.voice_transcription_service.process_incoming_voice_message(
                    message=message,
                    media_handle=payload.media_handle,
                    client_id=client.id,
                    telegram_message_id=payload.telegram_message_id,
                )
                return TelethonInboundResult(
                    status=voice_result.status,
                    reason=voice_result.reason,
                    client_id=client.id,
                    dialog_id=dialog.id,
                    message_id=message.id,
                )

            message = await self.message_repository.create_incoming_text_message(
                client_id=client.id,
                dialog_id=dialog.id,
                telegram_message_id=payload.telegram_message_id,
                text=normalized_text,
                raw_payload=payload.raw_payload,
                received_at=received_at,
            )
            logger.info(
                "inbound message persisted",
                extra={
                    "message_id": message.id,
                    "dialog_id": dialog.id,
                    "client_id": client.id,
                    "telegram_message_id": payload.telegram_message_id,
                },
            )
            await self.system_event_repository.create(
                event_type="inbound_message_saved",
                severity="info",
                message="Inbound message saved from Telethon.",
                payload={
                    "client_id": client.id,
                    "dialog_id": dialog.id,
                    "message_id": message.id,
                    "telegram_message_id": payload.telegram_message_id,
                    "content_type": payload.content_type,
                },
            )
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if self._is_duplicate_message_error(exc):
                return await self._duplicate(payload=payload, client=client, message=None)
            raise

        if self.draft_generation_service is not None:
            await self.draft_generation_service.generate_for_message(message)

        return TelethonInboundResult(
            status="saved",
            client_id=client.id,
            dialog_id=dialog.id,
            message_id=message.id,
        )

    async def _upsert_client(
        self,
        *,
        existing_client: Client | None,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        display_name: str,
        received_at: datetime,
    ) -> tuple[Client, bool]:
        if existing_client is None:
            client = await self.client_repository.create(
                telegram_user_id=telegram_user_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
                display_name=display_name,
                last_incoming_at=received_at,
            )
            return client, True

        client = await self.client_repository.update_from_inbound(
            existing_client,
            username=username,
            first_name=first_name,
            last_name=last_name,
            display_name=display_name,
            last_incoming_at=received_at,
        )
        return client, False

    async def _upsert_dialog(
        self,
        *,
        client_id: int,
        last_message_at: datetime,
        last_message_preview: str,
    ) -> tuple[Dialog, bool]:
        dialog = await self.dialog_repository.get_by_client_id(client_id)
        if dialog is None:
            dialog = await self.dialog_repository.create(
                client_id=client_id,
                last_message_at=last_message_at,
                last_message_preview=last_message_preview,
            )
            return dialog, True

        dialog = await self.dialog_repository.update_from_inbound(
            dialog,
            last_message_at=last_message_at,
            last_message_preview=last_message_preview,
        )
        return dialog, False

    async def _ignore(
        self,
        *,
        payload: TelethonInboundPayload,
        reason: str,
    ) -> TelethonInboundResult:
        logger.info(
            "telethon inbound event ignored",
            extra={
                "reason": reason,
                "telegram_message_id": payload.telegram_message_id,
                "telegram_user_id": payload.telegram_user_id,
                "chat_id": payload.chat_id,
            },
        )
        await self.system_event_repository.create(
            event_type="inbound_message_ignored",
            severity="info",
            message=f"Inbound Telethon event ignored: {reason}.",
            payload={
                "reason": reason,
                "telegram_message_id": payload.telegram_message_id,
                "telegram_user_id": payload.telegram_user_id,
                "chat_id": payload.chat_id,
            },
        )
        await self.session.commit()
        return TelethonInboundResult(status="ignored", reason=reason)

    async def _duplicate(
        self,
        *,
        payload: TelethonInboundPayload,
        client: Client,
        message: Message | None,
    ) -> TelethonInboundResult:
        logger.info(
            "duplicate inbound message skipped",
            extra={
                "telegram_message_id": payload.telegram_message_id,
                "client_id": client.id,
                "message_id": message.id if message is not None else None,
            },
        )
        await self.system_event_repository.create(
            event_type="inbound_duplicate_skipped",
            severity="info",
            message="Duplicate inbound text message skipped.",
            payload={
                "telegram_message_id": payload.telegram_message_id,
                "client_id": client.id,
                "message_id": message.id if message is not None else None,
            },
        )
        await self.session.commit()
        return TelethonInboundResult(
            status="duplicate",
            reason="duplicate_message",
            client_id=client.id,
            dialog_id=message.dialog_id if message is not None else None,
            message_id=message.id if message is not None else None,
        )

    @staticmethod
    def _build_display_name(
        *,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
    ) -> str:
        name_parts = [part for part in (first_name, last_name) if part]
        if name_parts:
            return " ".join(name_parts)
        if username:
            return f"@{username}"
        return str(telegram_user_id)

    def _get_ignore_reason(self, payload: TelethonInboundPayload) -> str | None:
        if payload.is_outgoing:
            return "outgoing_message"
        if not payload.is_private:
            return "non_private_chat"
        if payload.is_service:
            return "service_message"
        if payload.content_type == "unsupported_media" or payload.has_unsupported_media:
            return "unsupported_media"
        if payload.content_type == "voice" and (
            payload.media_handle is None or self.voice_transcription_service is None
        ):
            return "invalid_voice_payload"
        if payload.telegram_user_id is None:
            return "missing_sender"
        return None

    @staticmethod
    def _is_duplicate_message_error(exc: IntegrityError) -> bool:
        return "uq_messages_telegram_message_id_client_id" in (
            f"{exc} {getattr(exc, 'orig', '')}"
        )
