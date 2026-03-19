from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.logging import get_logger
from app.models.draft import Draft
from app.models.enums import DraftStatus, MessageSource
from app.repositories.audit_log import AuditLogRepository
from app.repositories.dialog import DialogRepository
from app.repositories.draft import DraftRepository
from app.repositories.message import MessageRepository
from app.repositories.system_event import SystemEventRepository
from app.telethon_client.sender import (
    TelethonSendConfigurationError,
    TelethonSendError,
    TelethonSendResult,
    TelethonSendService,
)
from app.utils.text import normalize_message_text


logger = get_logger(__name__)


@dataclass(slots=True)
class SendDraftResult:
    status: str
    reason: str | None = None
    draft: Draft | None = None
    outgoing_message_id: int | None = None


class SendDraftService:
    def __init__(
        self,
        *,
        session: Any,
        draft_repository: DraftRepository,
        dialog_repository: DialogRepository,
        message_repository: MessageRepository,
        system_event_repository: SystemEventRepository,
        audit_log_repository: AuditLogRepository,
        telethon_send_service: TelethonSendService,
    ) -> None:
        self.session = session
        self.draft_repository = draft_repository
        self.dialog_repository = dialog_repository
        self.message_repository = message_repository
        self.system_event_repository = system_event_repository
        self.audit_log_repository = audit_log_repository
        self.telethon_send_service = telethon_send_service

    async def send_draft(self, draft_id: int) -> SendDraftResult:
        draft = await self.draft_repository.get_by_id_for_update(draft_id)
        if draft is None:
            return SendDraftResult(status="error", reason="draft_not_found")

        send_text = normalize_message_text(draft.selected_variant_text or "")
        if draft.manual_override_text:
            send_text = normalize_message_text(draft.manual_override_text)

        block_reason = self._get_block_reason(draft, send_text)
        if block_reason is not None:
            logger.info("draft send blocked", extra={"draft_id": draft.id, "reason": block_reason})
            if block_reason == "already_sent":
                await self.system_event_repository.create(
                    event_type="duplicate_send_blocked",
                    severity="warning",
                    message="Duplicate draft send blocked.",
                    payload={"draft_id": draft.id, "status": draft.status.value},
                )
                await self.session.commit()
            return SendDraftResult(status="blocked", reason=block_reason, draft=draft)

        dialog = await self.dialog_repository.get_by_id(draft.dialog_id)
        if dialog is None or draft.client is None:
            return SendDraftResult(status="blocked", reason="invalid_dialog_state", draft=draft)

        source_type = self._determine_source_type(draft)
        logger.info(
            "draft send started",
            extra={"draft_id": draft.id, "client_id": draft.client_id, "dialog_id": draft.dialog_id},
        )
        await self.system_event_repository.create(
            event_type="draft_send_started",
            severity="info",
            message="Draft send started.",
            payload={"draft_id": draft.id, "client_id": draft.client_id, "dialog_id": draft.dialog_id},
        )

        try:
            send_result = await self.telethon_send_service.send_text(
                telegram_user_id=draft.client.telegram_user_id,
                text=send_text,
            )
        except (TelethonSendError, TelethonSendConfigurationError) as exc:
            logger.exception("draft send failed", extra={"draft_id": draft.id})
            await self.draft_repository.mark_send_failed(draft)
            await self.system_event_repository.create(
                event_type="draft_send_failed",
                severity="error",
                message="Draft send failed.",
                payload={
                    "draft_id": draft.id,
                    "client_id": draft.client_id,
                    "dialog_id": draft.dialog_id,
                    "error": str(exc),
                },
            )
            await self.session.commit()
            return SendDraftResult(status="failed", reason="send_failed", draft=draft)

        outgoing_message = await self._persist_success(
            draft=draft,
            dialog=dialog,
            send_text=send_text,
            send_result=send_result,
            source_type=source_type,
        )
        return SendDraftResult(
            status="sent",
            draft=draft,
            outgoing_message_id=outgoing_message.id,
        )

    async def _persist_success(
        self,
        *,
        draft: Draft,
        dialog: Any,
        send_text: str,
        send_result: TelethonSendResult,
        source_type: MessageSource,
    ) -> Any:
        sent_at = send_result.sent_at
        if sent_at is not None and sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        sent_at = sent_at or datetime.now(timezone.utc)

        outgoing_message = await self.message_repository.create_outgoing_text_message(
            client_id=draft.client_id,
            dialog_id=draft.dialog_id,
            telegram_message_id=send_result.telegram_message_id,
            text=send_text,
            source=source_type,
            raw_payload=send_result.raw_payload,
            sent_at=sent_at,
        )
        await self.draft_repository.mark_sent(
            draft,
            sent_message_id=outgoing_message.id,
            sent_at=datetime.now(timezone.utc),
        )
        if dialog.active_draft_id == draft.id:
            await self.dialog_repository.update_active_draft(dialog, active_draft_id=None)

        await self.system_event_repository.create(
            event_type="draft_sent",
            severity="info",
            message="Draft sent to client.",
            payload={
                "draft_id": draft.id,
                "client_id": draft.client_id,
                "dialog_id": draft.dialog_id,
                "outgoing_message_id": outgoing_message.id,
                "source_type": source_type.value,
            },
        )
        await self.audit_log_repository.create(
            entity_type="draft",
            entity_id=draft.id,
            action="sent_to_client",
            payload={
                "client_id": draft.client_id,
                "outgoing_message_id": outgoing_message.id,
                "source_type": source_type.value,
            },
        )
        await self.session.commit()
        logger.info(
            "draft send succeeded",
            extra={"draft_id": draft.id, "outgoing_message_id": outgoing_message.id},
        )
        return outgoing_message

    @staticmethod
    def _determine_source_type(draft: Draft) -> MessageSource:
        if draft.manual_override_text:
            return MessageSource.BOT_MANUAL
        return MessageSource.AI_GENERATED

    @staticmethod
    def _get_block_reason(draft: Draft, send_text: str | None) -> str | None:
        if draft.status == DraftStatus.SENT:
            return "already_sent"
        if draft.status == DraftStatus.OBSOLETE:
            return "draft_obsolete"
        if draft.status == DraftStatus.CANCELLED:
            return "draft_cancelled"
        if not send_text:
            return "empty_send_text"
        return None
