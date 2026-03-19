from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    ContentType,
    MessageDirection,
    MessageSource,
    SenderType,
    TranscriptionStatus,
)
from app.models.message import Message


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, message_id: int) -> Message | None:
        result = await self.session.execute(select(Message).where(Message.id == message_id))
        return result.scalar_one_or_none()

    async def get_by_telegram_message_id_and_client_id(
        self,
        *,
        telegram_message_id: int,
        client_id: int,
    ) -> Message | None:
        result = await self.session.execute(
            select(Message).where(
                Message.telegram_message_id == telegram_message_id,
                Message.client_id == client_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_recent_by_dialog_id(self, *, dialog_id: int, limit: int = 20) -> list[Message]:
        result = await self.session.execute(
            select(Message)
            .where(Message.dialog_id == dialog_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        return list(reversed(result.scalars().all()))

    async def create_incoming_text_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        text: str,
        raw_payload: dict[str, Any],
        received_at: datetime,
    ) -> Message:
        message = Message(
            client_id=client_id,
            dialog_id=dialog_id,
            telegram_message_id=telegram_message_id,
            direction=MessageDirection.INCOMING,
            sender_type=SenderType.CLIENT,
            content_type=ContentType.TEXT,
            source=MessageSource.TELETHON,
            text=text,
            raw_payload=raw_payload,
            transcription_status=TranscriptionStatus.NOT_NEEDED,
            received_at=received_at,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def create_incoming_voice_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        raw_payload: dict[str, Any],
        media_duration_seconds: int | None,
        received_at: datetime,
    ) -> Message:
        message = Message(
            client_id=client_id,
            dialog_id=dialog_id,
            telegram_message_id=telegram_message_id,
            direction=MessageDirection.INCOMING,
            sender_type=SenderType.CLIENT,
            content_type=ContentType.VOICE,
            source=MessageSource.TELETHON,
            text=None,
            raw_payload=raw_payload,
            transcription_status=TranscriptionStatus.PENDING,
            transcription_text=None,
            media_path=None,
            media_duration_seconds=media_duration_seconds,
            received_at=received_at,
        )
        self.session.add(message)
        await self.session.flush()
        return message

    async def update_media_path(
        self,
        message: Message,
        *,
        media_path: str | None,
    ) -> Message:
        message.media_path = media_path
        await self.session.flush()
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
        await self.session.flush()
        return message

    async def create_outgoing_text_message(
        self,
        *,
        client_id: int,
        dialog_id: int,
        telegram_message_id: int,
        text: str,
        source: MessageSource,
        raw_payload: dict[str, Any],
        sent_at: datetime,
    ) -> Message:
        message = Message(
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
            received_at=None,
        )
        self.session.add(message)
        await self.session.flush()
        return message
