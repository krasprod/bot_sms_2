from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, SmallInteger, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import DraftStatus, draft_status_enum
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.client import Client
    from app.models.dialog import Dialog
    from app.models.message import Message


class Draft(TimestampMixin, Base):
    __tablename__ = "drafts"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
    )
    dialog_id: Mapped[int] = mapped_column(
        ForeignKey("dialogs.id", ondelete="CASCADE"),
        nullable=False,
    )
    based_on_message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[DraftStatus] = mapped_column(
        draft_status_enum,
        nullable=False,
        default=DraftStatus.NEW,
        server_default=text("'new'"),
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    intent: Mapped[str | None] = mapped_column(nullable=True)
    emotion: Mapped[str | None] = mapped_column(nullable=True)
    variant_1: Mapped[str | None] = mapped_column(Text, nullable=True)
    variant_2: Mapped[str | None] = mapped_column(Text, nullable=True)
    variant_3: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_variant_number: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    selected_variant_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_rewrite_mode: Mapped[str | None] = mapped_column(nullable=True)
    manual_override_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    client: Mapped["Client"] = relationship(back_populates="drafts")
    dialog: Mapped["Dialog"] = relationship(
        back_populates="drafts",
        foreign_keys=[dialog_id],
    )
    based_on_message: Mapped["Message"] = relationship(
        back_populates="based_drafts",
        foreign_keys=[based_on_message_id],
    )
    sent_message: Mapped["Message | None"] = relationship(
        back_populates="sent_drafts",
        foreign_keys=[sent_message_id],
    )
