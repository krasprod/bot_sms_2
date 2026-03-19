from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.ai.draft_generation import (
    DraftGenerationError,
    OpenAIDraftGenerationService,
)
from app.logging import get_logger
from app.models.dialog import Dialog
from app.models.draft import Draft
from app.models.enums import ContentType, DraftStatus, TranscriptionStatus
from app.models.message import Message
from app.repositories.client import ClientRepository
from app.repositories.dialog import DialogRepository
from app.repositories.draft import DraftRepository
from app.repositories.message import MessageRepository
from app.repositories.style_profile import StyleProfileRepository
from app.repositories.system_event import SystemEventRepository
from app.repositories.template import TemplateRepository
from app.utils.text import normalize_message_text


logger = get_logger(__name__)


@dataclass(slots=True)
class DraftGenerationResult:
    status: str
    reason: str | None = None
    draft_id: int | None = None
    message_id: int | None = None


class AIContextBuilder:
    def __init__(
        self,
        *,
        client_repository: ClientRepository,
        dialog_repository: DialogRepository,
        message_repository: MessageRepository,
        style_profile_repository: StyleProfileRepository,
        template_repository: TemplateRepository,
        history_limit: int = 20,
    ) -> None:
        self.client_repository = client_repository
        self.dialog_repository = dialog_repository
        self.message_repository = message_repository
        self.style_profile_repository = style_profile_repository
        self.template_repository = template_repository
        self.history_limit = history_limit

    async def build_for_message(self, message: Message) -> dict[str, Any] | None:
        current_text = self._get_current_input_text(message)
        if not current_text:
            return None

        client = await self.client_repository.get_by_id(message.client_id)
        dialog = await self.dialog_repository.get_by_id(message.dialog_id)
        if client is None or dialog is None:
            return None

        recent_messages = await self.message_repository.list_recent_by_dialog_id(
            dialog_id=message.dialog_id,
            limit=self.history_limit,
        )
        style_profile = await self.style_profile_repository.get_active()
        templates = await self.template_repository.list_active()

        return {
            "current_message": {
                "message_id": message.id,
                "content_type": message.content_type.value,
                "text": current_text,
                "received_at": self._serialize_datetime(message.received_at),
            },
            "recent_messages": [self._serialize_message(item) for item in recent_messages],
            "client": {
                "display_name": client.display_name,
                "username": client.username,
                "lead_status": client.lead_status,
                "notes": client.notes,
            },
            "style_profile": (
                {
                    "name": style_profile.name,
                    "tone_default": style_profile.tone_default,
                    "do_rules": style_profile.do_rules,
                    "dont_rules": style_profile.dont_rules,
                    "example_replies": style_profile.example_replies,
                }
                if style_profile is not None
                else None
            ),
            "templates": [
                {
                    "category": template.category,
                    "name": template.name,
                    "text": template.text,
                }
                for template in templates
            ],
        }

    def _get_current_input_text(self, message: Message) -> str | None:
        if message.content_type == ContentType.TEXT:
            normalized = normalize_message_text(message.text or "")
            return normalized or None

        if (
            message.content_type == ContentType.VOICE
            and message.transcription_status == TranscriptionStatus.DONE
        ):
            normalized = normalize_message_text(message.transcription_text or "")
            return normalized or None

        return None

    def _serialize_message(self, message: Message) -> dict[str, Any]:
        return {
            "message_id": message.id,
            "direction": message.direction.value,
            "sender_type": message.sender_type.value,
            "content_type": message.content_type.value,
            "text": self._get_history_message_text(message),
            "created_at": self._serialize_datetime(message.created_at),
            "received_at": self._serialize_datetime(message.received_at),
            "sent_at": self._serialize_datetime(message.sent_at),
        }

    @staticmethod
    def _get_history_message_text(message: Message) -> str | None:
        if message.content_type == ContentType.TEXT:
            return normalize_message_text(message.text or "") or None
        if (
            message.content_type == ContentType.VOICE
            and message.transcription_status == TranscriptionStatus.DONE
        ):
            return normalize_message_text(message.transcription_text or "") or None
        if message.content_type == ContentType.VOICE:
            return "[Voice message]"
        return None

    @staticmethod
    def _serialize_datetime(value: datetime | None) -> str | None:
        return value.isoformat() if value is not None else None


class DraftGenerationService:
    def __init__(
        self,
        *,
        session: Any,
        draft_repository: DraftRepository,
        dialog_repository: DialogRepository,
        message_repository: MessageRepository,
        system_event_repository: SystemEventRepository,
        context_builder: AIContextBuilder,
        ai_generation_service: OpenAIDraftGenerationService,
        notification_service: Any | None = None,
    ) -> None:
        self.session = session
        self.draft_repository = draft_repository
        self.dialog_repository = dialog_repository
        self.message_repository = message_repository
        self.system_event_repository = system_event_repository
        self.context_builder = context_builder
        self.ai_generation_service = ai_generation_service
        self.notification_service = notification_service

    async def generate_for_message_id(self, message_id: int) -> DraftGenerationResult:
        message = await self.message_repository.get_by_id(message_id)
        if message is None:
            logger.warning(
                "draft generation skipped: message not found",
                extra={"message_id": message_id},
            )
            return DraftGenerationResult(
                status="skipped",
                reason="message_not_found",
                message_id=message_id,
            )

        return await self.generate_for_message(message)

    async def generate_for_message(self, message: Message) -> DraftGenerationResult:
        existing_draft = await self.draft_repository.get_by_based_on_message_id(message.id)
        if existing_draft is not None:
            logger.info(
                "draft generation skipped: draft already exists",
                extra={"message_id": message.id, "draft_id": existing_draft.id},
            )
            return DraftGenerationResult(
                status="skipped",
                reason="draft_already_exists",
                draft_id=existing_draft.id,
                message_id=message.id,
            )

        context = await self.context_builder.build_for_message(message)
        if context is None:
            reason = self._get_skip_reason(message)
            logger.info(
                "draft generation skipped",
                extra={"message_id": message.id, "reason": reason},
            )
            return DraftGenerationResult(
                status="skipped",
                reason=reason,
                message_id=message.id,
            )

        dialog = await self.dialog_repository.get_by_id(message.dialog_id)
        if dialog is None:
            logger.warning(
                "draft generation skipped: dialog not found",
                extra={"message_id": message.id, "dialog_id": message.dialog_id},
            )
            return DraftGenerationResult(status="skipped", reason="dialog_not_found", message_id=message.id)

        logger.info(
            "draft generation started",
            extra={"message_id": message.id, "dialog_id": dialog.id, "client_id": message.client_id},
        )
        await self.system_event_repository.create(
            event_type="draft_generation_started",
            severity="info",
            message="Draft generation started.",
            payload={"message_id": message.id, "dialog_id": dialog.id, "client_id": message.client_id},
        )

        try:
            generated = await self.ai_generation_service.generate(context)
        except DraftGenerationError as exc:
            logger.exception(
                "draft generation failed",
                extra={"message_id": message.id, "dialog_id": dialog.id},
            )
            failed_draft = await self.draft_repository.create(
                client_id=message.client_id,
                dialog_id=dialog.id,
                based_on_message_id=message.id,
                status=DraftStatus.FAILED,
            )
            await self._replace_active_draft(dialog=dialog, new_draft=failed_draft)
            await self.system_event_repository.create(
                event_type="draft_generation_failed",
                severity="error",
                message="Draft generation failed.",
                payload={
                    "message_id": message.id,
                    "dialog_id": dialog.id,
                    "client_id": message.client_id,
                    "draft_id": failed_draft.id,
                    "error": str(exc),
                },
            )
            await self.session.commit()
            return DraftGenerationResult(
                status="failed",
                reason="generation_failed",
                draft_id=failed_draft.id,
                message_id=message.id,
            )

        draft = await self.draft_repository.create(
            client_id=message.client_id,
            dialog_id=dialog.id,
            based_on_message_id=message.id,
            status=DraftStatus.NEW,
            summary=generated.summary,
            intent=generated.intent,
            emotion=generated.emotion,
            variant_1=generated.variant_1,
            variant_2=generated.variant_2,
            variant_3=generated.variant_3,
        )
        await self._replace_active_draft(dialog=dialog, new_draft=draft)
        await self.system_event_repository.create(
            event_type="draft_generated",
            severity="info",
            message="Draft generated successfully.",
            payload={
                "message_id": message.id,
                "dialog_id": dialog.id,
                "client_id": message.client_id,
                "draft_id": draft.id,
            },
        )
        await self.session.commit()
        logger.info(
            "draft generation succeeded",
            extra={"message_id": message.id, "dialog_id": dialog.id, "draft_id": draft.id},
        )
        if self.notification_service is not None:
            try:
                await self.notification_service.notify_draft(draft.id)
            except Exception as exc:
                logger.exception(
                    "draft notification failed unexpectedly",
                    extra={"draft_id": draft.id},
                )
                await self.system_event_repository.create(
                    event_type="bot_notification_failed",
                    severity="error",
                    message="Bot notification failed unexpectedly after draft generation.",
                    payload={"draft_id": draft.id, "error": str(exc)},
                )
                await self.session.commit()
        return DraftGenerationResult(
            status="generated",
            draft_id=draft.id,
            message_id=message.id,
        )

    async def _replace_active_draft(self, *, dialog: Dialog, new_draft: Draft) -> None:
        old_active_draft = await self._get_obsoletable_active_draft(dialog)
        if old_active_draft is not None:
            await self.draft_repository.mark_obsolete(old_active_draft)
            await self.system_event_repository.create(
                event_type="old_active_draft_obsoleted",
                severity="info",
                message="Previous active draft marked obsolete.",
                payload={
                    "dialog_id": dialog.id,
                    "old_draft_id": old_active_draft.id,
                    "new_draft_id": new_draft.id,
                },
            )

        await self.dialog_repository.update_active_draft(dialog, active_draft_id=new_draft.id)

    async def _get_obsoletable_active_draft(self, dialog: Dialog) -> Draft | None:
        if dialog.active_draft_id is None:
            return None

        active_draft = await self.draft_repository.get_by_id(dialog.active_draft_id)
        if active_draft is None:
            return None

        if active_draft.status in {DraftStatus.SENT, DraftStatus.CANCELLED}:
            return None

        return active_draft

    @staticmethod
    def _get_skip_reason(message: Message) -> str:
        if message.content_type == ContentType.VOICE:
            if message.transcription_status != TranscriptionStatus.DONE:
                return "voice_transcription_not_done"
            return "voice_transcription_empty"
        return "empty_message_text"
