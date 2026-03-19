from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    ContentType,
    MessageDirection,
    MessageSource,
    SenderType,
    TranscriptionStatus,
    content_type_enum,
    message_direction_enum,
    message_source_enum,
    sender_type_enum,
    transcription_status_enum,
)
from app.models.mixins import CreatedAtMixin

if TYPE_CHECKING:
    from app.models.client import Client
    from app.models.dialog import Dialog
    from app.models.draft import Draft


class Message(CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint(
            "telegram_message_id",
            "client_id",
            name="uq_messages_telegram_message_id_client_id",
        ),
        Index("ix_messages_client_id_created_at", "client_id", "created_at"),
        Index("ix_messages_dialog_id_created_at", "dialog_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
    )
    dialog_id: Mapped[int] = mapped_column(
        ForeignKey("dialogs.id", ondelete="CASCADE"),
        nullable=False,
    )
    telegram_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    direction: Mapped[MessageDirection] = mapped_column(message_direction_enum, nullable=False)
    sender_type: Mapped[SenderType] = mapped_column(sender_type_enum, nullable=False)
    content_type: Mapped[ContentType] = mapped_column(content_type_enum, nullable=False)
    source: Mapped[MessageSource] = mapped_column(message_source_enum, nullable=False)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    transcription_status: Mapped[TranscriptionStatus] = mapped_column(
        transcription_status_enum,
        nullable=False,
        default=TranscriptionStatus.NOT_NEEDED,
        server_default=text("'not_needed'"),
    )
    transcription_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_path: Mapped[str | None] = mapped_column(nullable=True)
    media_duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    client: Mapped["Client"] = relationship(back_populates="messages")
    dialog: Mapped["Dialog"] = relationship(back_populates="messages")
    based_drafts: Mapped[list["Draft"]] = relationship(
        back_populates="based_on_message",
        foreign_keys="Draft.based_on_message_id",
    )
    sent_drafts: Mapped[list["Draft"]] = relationship(
        back_populates="sent_message",
        foreign_keys="Draft.sent_message_id",
    )
