from __future__ import annotations

from enum import Enum

from sqlalchemy import Enum as SQLEnum


def _enum_values(enum_class: type[Enum]) -> list[str]:
    return [member.value for member in enum_class]


class MessageDirection(str, Enum):
    INCOMING = "incoming"
    OUTGOING = "outgoing"


class SenderType(str, Enum):
    CLIENT = "client"
    OWNER = "owner"
    SYSTEM = "system"


class ContentType(str, Enum):
    TEXT = "text"
    VOICE = "voice"


class MessageSource(str, Enum):
    TELETHON = "telethon"
    BOT_MANUAL = "bot_manual"
    AI_GENERATED = "ai_generated"


class TranscriptionStatus(str, Enum):
    NOT_NEEDED = "not_needed"
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class DraftStatus(str, Enum):
    NEW = "new"
    SELECTED = "selected"
    REWRITTEN = "rewritten"
    SENT = "sent"
    CANCELLED = "cancelled"
    FAILED = "failed"
    OBSOLETE = "obsolete"
    SEND_FAILED = "send_failed"


message_direction_enum = SQLEnum(
    MessageDirection,
    name="message_direction",
    values_callable=_enum_values,
)

sender_type_enum = SQLEnum(
    SenderType,
    name="sender_type",
    values_callable=_enum_values,
)

content_type_enum = SQLEnum(
    ContentType,
    name="content_type",
    values_callable=_enum_values,
)

message_source_enum = SQLEnum(
    MessageSource,
    name="message_source",
    values_callable=_enum_values,
)

transcription_status_enum = SQLEnum(
    TranscriptionStatus,
    name="transcription_status",
    values_callable=_enum_values,
)

draft_status_enum = SQLEnum(
    DraftStatus,
    name="draft_status",
    values_callable=_enum_values,
)


__all__ = [
    "ContentType",
    "DraftStatus",
    "MessageDirection",
    "MessageSource",
    "SenderType",
    "TranscriptionStatus",
    "content_type_enum",
    "draft_status_enum",
    "message_direction_enum",
    "message_source_enum",
    "sender_type_enum",
    "transcription_status_enum",
]
