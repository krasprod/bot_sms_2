from sqlalchemy import Index, UniqueConstraint

import app.models  # noqa: F401
from app.db.base import Base
from app.models.enums import (
    ContentType,
    DraftStatus,
    MessageDirection,
    MessageSource,
    SenderType,
    TranscriptionStatus,
)


def test_metadata_contains_expected_tables() -> None:
    expected_tables = {
        "audit_logs",
        "clients",
        "dialogs",
        "drafts",
        "messages",
        "style_profiles",
        "system_events",
        "templates",
    }

    assert expected_tables.issubset(set(Base.metadata.tables))


def test_messages_constraints_and_indexes() -> None:
    messages_table = Base.metadata.tables["messages"]

    unique_constraints = {
        constraint.name
        for constraint in messages_table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    index_names = {
        index.name
        for index in messages_table.indexes
        if isinstance(index, Index)
    }

    assert "uq_messages_telegram_message_id_client_id" in unique_constraints
    assert "ix_messages_client_id_created_at" in index_names
    assert "ix_messages_dialog_id_created_at" in index_names


def test_enum_values_match_expected_contract() -> None:
    assert MessageDirection.INCOMING.value == "incoming"
    assert SenderType.OWNER.value == "owner"
    assert ContentType.VOICE.value == "voice"
    assert MessageSource.AI_GENERATED.value == "ai_generated"
    assert TranscriptionStatus.NOT_NEEDED.value == "not_needed"
    assert DraftStatus.SEND_FAILED.value == "send_failed"
