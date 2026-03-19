"""Initial schema.

Revision ID: 20260319_0001
Revises:
Create Date: 2026-03-19 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "20260319_0001"
down_revision = None
branch_labels = None
depends_on = None


message_direction = postgresql.ENUM(
    "incoming",
    "outgoing",
    name="message_direction",
)
sender_type = postgresql.ENUM(
    "client",
    "owner",
    "system",
    name="sender_type",
)
content_type = postgresql.ENUM(
    "text",
    "voice",
    name="content_type",
)
message_source = postgresql.ENUM(
    "telethon",
    "bot_manual",
    "ai_generated",
    name="message_source",
)
transcription_status = postgresql.ENUM(
    "not_needed",
    "pending",
    "done",
    "failed",
    name="transcription_status",
)
draft_status = postgresql.ENUM(
    "new",
    "selected",
    "rewritten",
    "sent",
    "cancelled",
    "failed",
    "obsolete",
    "send_failed",
    name="draft_status",
)


def upgrade() -> None:
    bind = op.get_bind()
    message_direction.create(bind, checkfirst=True)
    sender_type.create(bind, checkfirst=True)
    content_type.create(bind, checkfirst=True)
    message_source.create(bind, checkfirst=True)
    transcription_status.create(bind, checkfirst=True)
    draft_status.create(bind, checkfirst=True)

    op.create_table(
        "clients",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("first_name", sa.String(), nullable=True),
        sa.Column("last_name", sa.String(), nullable=True),
        sa.Column("display_name", sa.String(), nullable=True),
        sa.Column("lead_status", sa.String(), nullable=True),
        sa.Column(
            "tags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_blocked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_incoming_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_outgoing_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clients")),
    )
    op.create_index("ix_clients_telegram_user_id", "clients", ["telegram_user_id"], unique=True)

    op.create_table(
        "style_profiles",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("tone_default", sa.Text(), nullable=True),
        sa.Column(
            "do_rules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "dont_rules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "example_replies",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_style_profiles")),
    )

    op.create_table(
        "templates",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_templates")),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("entity_type", sa.String(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_logs")),
    )

    op.create_table(
        "system_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("severity", sa.String(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_system_events")),
    )

    op.create_table(
        "dialogs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("client_id", sa.BigInteger(), nullable=False),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_message_preview", sa.Text(), nullable=True),
        sa.Column("unread_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("active_draft_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE", name=op.f("fk_dialogs_client_id_clients")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dialogs")),
        sa.UniqueConstraint("client_id", name="uq_dialogs_client_id"),
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("client_id", sa.BigInteger(), nullable=False),
        sa.Column("dialog_id", sa.BigInteger(), nullable=False),
        sa.Column("telegram_message_id", sa.BigInteger(), nullable=False),
        sa.Column("direction", message_direction, nullable=False),
        sa.Column("sender_type", sender_type, nullable=False),
        sa.Column("content_type", content_type, nullable=False),
        sa.Column("source", message_source, nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "transcription_status",
            transcription_status,
            server_default=sa.text("'not_needed'"),
            nullable=False,
        ),
        sa.Column("transcription_text", sa.Text(), nullable=True),
        sa.Column("media_path", sa.String(), nullable=True),
        sa.Column("media_duration_seconds", sa.Integer(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE", name=op.f("fk_messages_client_id_clients")),
        sa.ForeignKeyConstraint(["dialog_id"], ["dialogs.id"], ondelete="CASCADE", name=op.f("fk_messages_dialog_id_dialogs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        sa.UniqueConstraint(
            "telegram_message_id",
            "client_id",
            name="uq_messages_telegram_message_id_client_id",
        ),
    )
    op.create_index(
        "ix_messages_client_id_created_at",
        "messages",
        ["client_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_messages_dialog_id_created_at",
        "messages",
        ["dialog_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "drafts",
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("client_id", sa.BigInteger(), nullable=False),
        sa.Column("dialog_id", sa.BigInteger(), nullable=False),
        sa.Column("based_on_message_id", sa.BigInteger(), nullable=False),
        sa.Column("status", draft_status, server_default=sa.text("'new'"), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("intent", sa.String(), nullable=True),
        sa.Column("emotion", sa.String(), nullable=True),
        sa.Column("variant_1", sa.Text(), nullable=True),
        sa.Column("variant_2", sa.Text(), nullable=True),
        sa.Column("variant_3", sa.Text(), nullable=True),
        sa.Column("selected_variant_number", sa.SmallInteger(), nullable=True),
        sa.Column("selected_variant_text", sa.Text(), nullable=True),
        sa.Column("last_rewrite_mode", sa.String(), nullable=True),
        sa.Column("manual_override_text", sa.Text(), nullable=True),
        sa.Column("sent_message_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["based_on_message_id"], ["messages.id"], ondelete="RESTRICT", name=op.f("fk_drafts_based_on_message_id_messages")),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE", name=op.f("fk_drafts_client_id_clients")),
        sa.ForeignKeyConstraint(["dialog_id"], ["dialogs.id"], ondelete="CASCADE", name=op.f("fk_drafts_dialog_id_dialogs")),
        sa.ForeignKeyConstraint(["sent_message_id"], ["messages.id"], ondelete="SET NULL", name=op.f("fk_drafts_sent_message_id_messages")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drafts")),
    )

    op.create_foreign_key(
        op.f("fk_dialogs_active_draft_id_drafts"),
        "dialogs",
        "drafts",
        ["active_draft_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_dialogs_active_draft_id_drafts"), "dialogs", type_="foreignkey")
    op.drop_table("drafts")
    op.drop_index("ix_messages_dialog_id_created_at", table_name="messages")
    op.drop_index("ix_messages_client_id_created_at", table_name="messages")
    op.drop_table("messages")
    op.drop_table("dialogs")
    op.drop_table("system_events")
    op.drop_table("audit_logs")
    op.drop_table("templates")
    op.drop_table("style_profiles")
    op.drop_index("ix_clients_telegram_user_id", table_name="clients")
    op.drop_table("clients")

    bind = op.get_bind()
    draft_status.drop(bind, checkfirst=True)
    transcription_status.drop(bind, checkfirst=True)
    message_source.drop(bind, checkfirst=True)
    content_type.drop(bind, checkfirst=True)
    sender_type.drop(bind, checkfirst=True)
    message_direction.drop(bind, checkfirst=True)
