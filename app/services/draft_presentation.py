from __future__ import annotations

from datetime import datetime
from html import escape

from app.models.client import Client
from app.models.draft import Draft
from app.models.enums import ContentType, MessageDirection, SenderType, TranscriptionStatus
from app.models.message import Message


class DraftPresentationService:
    def format_draft_card(self, draft: Draft) -> str:
        client = draft.client
        source_message = draft.based_on_message

        client_name = escape(client.display_name or f"Client #{draft.client_id}")
        username = f"@{client.username}" if client.username else "—"
        lead_status = escape(client.lead_status) if client.lead_status else "—"
        incoming_type = source_message.content_type.value
        incoming_text = escape(self._message_text(source_message))
        summary = escape(draft.summary or "—")
        intent = escape(draft.intent or "—")
        emotion = escape(draft.emotion or "—")
        selection_state = escape(self._selection_state(draft))
        selected_text = escape(draft.selected_variant_text or "—")
        manual_text = escape(draft.manual_override_text or "—")

        return "\n".join(
            [
                "<b>Draft Card</b>",
                f"<b>Client:</b> {client_name}",
                f"<b>Username:</b> {escape(username)}",
                f"<b>Lead status:</b> {lead_status}",
                f"<b>Draft status:</b> {escape(draft.status.value)}",
                f"<b>Incoming type:</b> {escape(incoming_type)}",
                f"<b>Incoming text:</b> {incoming_text}",
                "",
                f"<b>Summary:</b> {summary}",
                f"<b>Intent:</b> {intent}",
                f"<b>Emotion:</b> {emotion}",
                "",
                f"<b>1.</b> {escape(draft.variant_1 or '—')}",
                f"<b>2.</b> {escape(draft.variant_2 or '—')}",
                f"<b>3.</b> {escape(draft.variant_3 or '—')}",
                "",
                f"<b>Current selection:</b> {selection_state}",
                f"<b>Selected text:</b> {selected_text}",
                f"<b>Manual text:</b> {manual_text}",
            ]
        )

    def format_history(self, draft: Draft, messages: list[Message]) -> str:
        client_name = escape(draft.client.display_name or f"Client #{draft.client_id}")
        lines = [
            "<b>Dialog History</b>",
            f"<b>Client:</b> {client_name}",
            "",
        ]

        if not messages:
            lines.append("История пуста.")
            return "\n".join(lines)

        for message in messages:
            author = escape(self._message_author(message))
            timestamp = escape(self._format_timestamp(message))
            text = escape(self._message_text(message))
            lines.append(f"<b>{author}</b> [{timestamp}]")
            lines.append(text)
            lines.append("")

        return "\n".join(lines).rstrip()

    def format_clients_list(self, clients: list[Client]) -> str:
        if not clients:
            return "Клиентов пока нет."

        lines = ["<b>Clients</b>", ""]
        for index, client in enumerate(clients, start=1):
            name = escape(client.display_name or f"Client #{client.id}")
            username = f" @{client.username}" if client.username else ""
            lead_status = f" [{escape(client.lead_status)}]" if client.lead_status else ""
            lines.append(f"{index}. {name}{escape(username)}{lead_status}")

        return "\n".join(lines)

    @staticmethod
    def _selection_state(draft: Draft) -> str:
        if draft.manual_override_text:
            return "manual_text"
        if draft.selected_variant_number is not None:
            return f"variant_{draft.selected_variant_number}"
        return "not_selected"

    @staticmethod
    def _message_author(message: Message) -> str:
        if message.sender_type == SenderType.CLIENT or message.direction == MessageDirection.INCOMING:
            return "client"
        if message.sender_type == SenderType.OWNER or message.direction == MessageDirection.OUTGOING:
            return "owner"
        return "system"

    @staticmethod
    def _format_timestamp(message: Message) -> str:
        value = message.received_at or message.sent_at or message.created_at or datetime.utcnow()
        return value.strftime("%d.%m %H:%M")

    @staticmethod
    def _message_text(message: Message) -> str:
        if message.content_type == ContentType.TEXT:
            return message.text or "text unavailable"
        if (
            message.content_type == ContentType.VOICE
            and message.transcription_status == TranscriptionStatus.DONE
            and message.transcription_text
        ):
            return message.transcription_text
        if message.content_type == ContentType.VOICE:
            return "voice without transcription"
        return "unsupported message"
