from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.client import Client
    from app.models.draft import Draft
    from app.models.message import Message


class Dialog(TimestampMixin, Base):
    __tablename__ = "dialogs"
    __table_args__ = (
        UniqueConstraint("client_id", name="uq_dialogs_client_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    client_id: Mapped[int] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
    )
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_message_preview: Mapped[str | None] = mapped_column(Text, nullable=True)
    unread_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    active_draft_id: Mapped[int | None] = mapped_column(
        ForeignKey("drafts.id", ondelete="SET NULL"),
        nullable=True,
    )

    client: Mapped["Client"] = relationship(back_populates="dialogs")
    messages: Mapped[list["Message"]] = relationship(back_populates="dialog")
    drafts: Mapped[list["Draft"]] = relationship(
        back_populates="dialog",
        foreign_keys="Draft.dialog_id",
    )
    active_draft: Mapped["Draft | None"] = relationship(
        "Draft",
        foreign_keys=[active_draft_id],
        post_update=True,
    )
