from __future__ import annotations

import asyncio
import signal
from dataclasses import dataclass
from datetime import timezone
from typing import Any

from telethon import TelegramClient, events
from telethon.sessions import StringSession

from app.config import Settings, get_settings
from app.db.session import AsyncSessionFactory
from app.ai import OpenAIDraftGenerationService, OpenAITranscriptionService
from app.logging import configure_logging, get_logger
from app.media import LocalVoiceMediaStorage
from app.repositories import (
    ClientRepository,
    DialogRepository,
    DraftRepository,
    MessageRepository,
    StyleProfileRepository,
    SystemEventRepository,
    TemplateRepository,
)
from app.services import (
    AIContextBuilder,
    BotNotificationService,
    DraftGenerationService,
    TelethonInboundPayload,
    TelethonInboundService,
    VoiceTranscriptionService,
)


logger = get_logger(__name__)


@dataclass(slots=True)
class TelethonCredentials:
    api_id: int
    api_hash: str
    session_string: str


class TelethonInboundWorker:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.client: TelegramClient | None = None

    async def run(self) -> None:
        configure_logging(service_name="telethon-worker")
        credentials = self._require_credentials()
        self.client = TelegramClient(
            StringSession(credentials.session_string),
            credentials.api_id,
            credentials.api_hash,
        )

        self.client.add_event_handler(self._handle_new_message, events.NewMessage())
        self._install_signal_handlers()

        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized.")

        logger.info("telethon worker started")
        await self._record_worker_started_event()

        try:
            await self.client.run_until_disconnected()
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        if self.client is not None and self.client.is_connected():
            logger.info("telethon worker shutting down")
            await self.client.disconnect()

    def _require_credentials(self) -> TelethonCredentials:
        missing_fields: list[str] = []
        if self.settings.telegram_api_id is None:
            missing_fields.append("TELEGRAM_API_ID")
        if not self.settings.telegram_api_hash:
            missing_fields.append("TELEGRAM_API_HASH")
        if not self.settings.telethon_session_string:
            missing_fields.append("TELETHON_SESSION_STRING")

        if missing_fields:
            raise RuntimeError(
                "Missing required Telethon settings: " + ", ".join(missing_fields)
            )

        return TelethonCredentials(
            api_id=self.settings.telegram_api_id,
            api_hash=self.settings.telegram_api_hash,
            session_string=self.settings.telethon_session_string,
        )

    def _install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(
                    sig,
                    lambda current_signal=sig: asyncio.create_task(
                        self._handle_shutdown_signal(current_signal)
                    ),
                )
            except NotImplementedError:
                logger.warning(
                    "signal handlers are not supported on this platform",
                    extra={"signal": sig.name},
                )

    async def _handle_shutdown_signal(self, received_signal: signal.Signals) -> None:
        logger.info("shutdown signal received", extra={"signal": received_signal.name})
        await self.shutdown()

    async def _record_worker_started_event(self) -> None:
        async with AsyncSessionFactory() as session:
            repository = SystemEventRepository(session)
            await repository.create(
                event_type="telethon_worker_started",
                severity="info",
                message="Telethon inbound worker started.",
                payload={"service": "telethon-worker"},
            )
            await session.commit()

    async def _handle_new_message(self, event: events.NewMessage.Event) -> None:
        payload = await self._build_payload(event)
        async with AsyncSessionFactory() as session:
            client_repository = ClientRepository(session)
            dialog_repository = DialogRepository(session)
            message_repository = MessageRepository(session)
            system_event_repository = SystemEventRepository(session)
            draft_generation_service = DraftGenerationService(
                session=session,
                draft_repository=DraftRepository(session),
                dialog_repository=dialog_repository,
                message_repository=message_repository,
                system_event_repository=system_event_repository,
                context_builder=AIContextBuilder(
                    client_repository=client_repository,
                    dialog_repository=dialog_repository,
                    message_repository=message_repository,
                    style_profile_repository=StyleProfileRepository(session),
                    template_repository=TemplateRepository(session),
                ),
                ai_generation_service=OpenAIDraftGenerationService(self.settings),
                notification_service=BotNotificationService(settings=self.settings),
            )
            service = TelethonInboundService(
                session=session,
                client_repository=client_repository,
                dialog_repository=dialog_repository,
                message_repository=message_repository,
                system_event_repository=system_event_repository,
                voice_transcription_service=VoiceTranscriptionService(
                    session=session,
                    message_repository=message_repository,
                    system_event_repository=system_event_repository,
                    transcription_service=OpenAITranscriptionService(self.settings),
                    media_storage=LocalVoiceMediaStorage(self.settings),
                    draft_generation_service=draft_generation_service,
                ),
                draft_generation_service=draft_generation_service,
            )
            result = await service.handle(payload)
            logger.info(
                "telethon inbound event handled",
                extra={
                    "status": result.status,
                    "reason": result.reason,
                    "telegram_message_id": payload.telegram_message_id,
                    "client_id": result.client_id,
                    "dialog_id": result.dialog_id,
                    "message_id": result.message_id,
                },
            )

    async def _build_payload(self, event: events.NewMessage.Event) -> TelethonInboundPayload:
        message = event.message
        received_at = message.date
        if received_at is not None and received_at.tzinfo is None:
            received_at = received_at.replace(tzinfo=timezone.utc)

        is_outgoing = bool(getattr(message, "out", False))
        is_private = bool(event.is_private)
        is_service = message.action is not None
        content_type = self._classify_content_type(message)
        has_unsupported_media = content_type == "unsupported_media"

        username: str | None = None
        first_name: str | None = None
        last_name: str | None = None
        sender_id = event.sender_id

        if is_private and not is_outgoing and not is_service and not has_unsupported_media:
            sender = await event.get_sender()
            if sender is not None:
                username = getattr(sender, "username", None)
                first_name = getattr(sender, "first_name", None)
                last_name = getattr(sender, "last_name", None)
                sender_id = getattr(sender, "id", sender_id)

        raw_payload = self._build_raw_payload(
            event=event,
            is_private=is_private,
            is_outgoing=is_outgoing,
            is_service=is_service,
            has_unsupported_media=has_unsupported_media,
            sender_id=sender_id,
        )

        return TelethonInboundPayload(
            telegram_message_id=message.id,
            telegram_user_id=sender_id,
            chat_id=event.chat_id,
            is_private=is_private,
            is_outgoing=is_outgoing,
            is_service=is_service,
            has_unsupported_media=has_unsupported_media,
            username=username,
            first_name=first_name,
            last_name=last_name,
            content_type=content_type,
            text=message.message,
            received_at=received_at,
            raw_payload=raw_payload,
            media_duration_seconds=getattr(message, "duration", None),
            media_handle=message if content_type == "voice" else None,
        )

    @staticmethod
    def _build_raw_payload(
        *,
        event: events.NewMessage.Event,
        is_private: bool,
        is_outgoing: bool,
        is_service: bool,
        has_unsupported_media: bool,
        sender_id: int | None,
    ) -> dict[str, Any]:
        message = event.message
        return {
            "telegram_message_id": message.id,
            "chat_id": event.chat_id,
            "sender_id": sender_id,
            "date": message.date.isoformat() if message.date is not None else None,
            "is_private": is_private,
            "is_outgoing": is_outgoing,
            "is_service": is_service,
            "has_unsupported_media": has_unsupported_media,
            "content_type": TelethonInboundWorker._classify_content_type(message),
            "media_duration_seconds": getattr(message, "duration", None),
            "reply_to_message_id": getattr(message.reply_to, "reply_to_msg_id", None),
        }

    @staticmethod
    def _classify_content_type(message: Any) -> str:
        if bool(getattr(message, "voice", None)):
            return "voice"
        if any(
            bool(getattr(message, attribute, None))
            for attribute in (
                "audio",
                "photo",
                "video",
                "video_note",
                "document",
                "sticker",
                "gif",
            )
        ):
            return "unsupported_media"
        return "text"
