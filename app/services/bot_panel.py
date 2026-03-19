from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.logging import get_logger
from app.models.client import Client
from app.models.draft import Draft
from app.models.enums import DraftStatus
from app.models.message import Message
from app.repositories.client import ClientRepository
from app.repositories.dialog import DialogRepository
from app.repositories.draft import DraftRepository
from app.repositories.message import MessageRepository
from app.repositories.system_event import SystemEventRepository
from app.utils.text import normalize_message_text


logger = get_logger(__name__)


@dataclass(slots=True)
class BotDraftActionResult:
    status: str
    reason: str | None = None
    draft: Draft | None = None


class BotAccessService:
    def __init__(
        self,
        *,
        session_factory: Any,
        owner_telegram_id: int,
    ) -> None:
        self.session_factory = session_factory
        self.owner_telegram_id = owner_telegram_id

    async def ensure_message_access(self, message: Any) -> bool:
        user_id = getattr(getattr(message, "from_user", None), "id", None)
        if user_id == self.owner_telegram_id:
            return True

        await message.answer("Access denied")
        await self._record_access_denied(user_id=user_id, update_type="message")
        return False

    async def ensure_callback_access(self, callback: Any) -> bool:
        user_id = getattr(getattr(callback, "from_user", None), "id", None)
        if user_id == self.owner_telegram_id:
            return True

        await callback.answer("Access denied", show_alert=True)
        await self._record_access_denied(user_id=user_id, update_type="callback_query")
        return False

    async def _record_access_denied(self, *, user_id: int | None, update_type: str) -> None:
        async with self.session_factory() as session:
            repository = SystemEventRepository(session)
            await repository.create(
                event_type="bot_access_denied",
                severity="warning",
                message="Unauthorized bot-panel access denied.",
                payload={"user_id": user_id, "update_type": update_type},
            )
            await session.commit()


class BotDraftService:
    def __init__(
        self,
        *,
        session: Any,
        client_repository: ClientRepository,
        dialog_repository: DialogRepository,
        draft_repository: DraftRepository,
        message_repository: MessageRepository,
        system_event_repository: SystemEventRepository,
    ) -> None:
        self.session = session
        self.client_repository = client_repository
        self.dialog_repository = dialog_repository
        self.draft_repository = draft_repository
        self.message_repository = message_repository
        self.system_event_repository = system_event_repository

    async def list_active_drafts(self, *, limit: int = 10) -> list[Draft]:
        return await self.draft_repository.list_active(limit=limit)

    async def list_recent_drafts(self, *, limit: int = 10) -> list[Draft]:
        return await self.draft_repository.list_recent(limit=limit)

    async def list_recent_clients(self, *, limit: int = 10) -> list[Client]:
        return await self.client_repository.list_recent(limit=limit)

    async def get_draft(self, draft_id: int) -> Draft | None:
        return await self.draft_repository.get_by_id_with_details(draft_id)

    async def record_draft_viewed(self, draft: Draft) -> None:
        await self.system_event_repository.create(
            event_type="draft_viewed",
            severity="info",
            message="Draft viewed in owner bot-panel.",
            payload={
                "draft_id": draft.id,
                "client_id": draft.client_id,
                "dialog_id": draft.dialog_id,
            },
        )
        await self.session.commit()

    async def select_variant(self, draft_id: int, variant_number: int) -> BotDraftActionResult:
        draft = await self.draft_repository.get_by_id_with_details(draft_id)
        if draft is None:
            return BotDraftActionResult(status="error", reason="draft_not_found")

        if draft.status in {DraftStatus.OBSOLETE, DraftStatus.SENT, DraftStatus.CANCELLED}:
            return BotDraftActionResult(status="blocked", reason="draft_not_selectable", draft=draft)

        selected_text = getattr(draft, f"variant_{variant_number}", None)
        if not selected_text:
            return BotDraftActionResult(status="blocked", reason="variant_unavailable", draft=draft)

        await self.draft_repository.select_variant(
            draft,
            variant_number=variant_number,
            selected_text=selected_text,
        )
        await self.system_event_repository.create(
            event_type="draft_selected",
            severity="info",
            message="Draft variant selected in owner bot-panel.",
            payload={
                "draft_id": draft.id,
                "client_id": draft.client_id,
                "dialog_id": draft.dialog_id,
                "variant_number": variant_number,
            },
        )
        await self.session.commit()
        logger.info(
            "draft variant selected",
            extra={"draft_id": draft.id, "variant_number": variant_number},
        )
        return BotDraftActionResult(status="selected", draft=draft)

    async def save_manual_text(self, draft_id: int, manual_text: str) -> BotDraftActionResult:
        draft = await self.draft_repository.get_by_id_with_details(draft_id)
        if draft is None:
            return BotDraftActionResult(status="error", reason="draft_not_found")

        if draft.status in {DraftStatus.OBSOLETE, DraftStatus.SENT, DraftStatus.CANCELLED}:
            return BotDraftActionResult(status="blocked", reason="draft_not_editable", draft=draft)

        normalized_text = normalize_message_text(manual_text)
        if not normalized_text:
            return BotDraftActionResult(status="blocked", reason="empty_manual_text", draft=draft)

        await self.draft_repository.save_manual_text(draft, manual_text=normalized_text)
        await self.system_event_repository.create(
            event_type="manual_text_saved",
            severity="info",
            message="Manual text saved for draft in owner bot-panel.",
            payload={
                "draft_id": draft.id,
                "client_id": draft.client_id,
                "dialog_id": draft.dialog_id,
            },
        )
        await self.session.commit()
        logger.info("manual draft text saved", extra={"draft_id": draft.id})
        return BotDraftActionResult(status="saved", draft=draft)

    async def cancel_draft(self, draft_id: int) -> BotDraftActionResult:
        draft = await self.draft_repository.get_by_id_with_details(draft_id)
        if draft is None:
            return BotDraftActionResult(status="error", reason="draft_not_found")

        if draft.status in {DraftStatus.OBSOLETE, DraftStatus.SENT, DraftStatus.CANCELLED}:
            return BotDraftActionResult(status="blocked", reason="draft_not_cancellable", draft=draft)

        await self.draft_repository.cancel(draft)
        dialog = await self.dialog_repository.get_by_id(draft.dialog_id)
        if dialog is not None and dialog.active_draft_id == draft.id:
            await self.dialog_repository.update_active_draft(dialog, active_draft_id=None)
        await self.session.commit()
        logger.info("draft cancelled in bot-panel", extra={"draft_id": draft.id})
        return BotDraftActionResult(status="cancelled", draft=draft)

    async def get_history(
        self,
        draft_id: int,
        *,
        limit: int = 12,
    ) -> tuple[Draft | None, list[Message]]:
        draft = await self.draft_repository.get_by_id_with_details(draft_id)
        if draft is None:
            return None, []

        messages = await self.message_repository.list_recent_by_dialog_id(
            dialog_id=draft.dialog_id,
            limit=limit,
        )
        await self.system_event_repository.create(
            event_type="draft_history_viewed",
            severity="info",
            message="Draft dialog history viewed in owner bot-panel.",
            payload={
                "draft_id": draft.id,
                "client_id": draft.client_id,
                "dialog_id": draft.dialog_id,
            },
        )
        await self.session.commit()
        return draft, messages

    async def record_manual_input_cancelled(self, draft_id: int | None) -> None:
        await self.system_event_repository.create(
            event_type="manual_input_cancelled",
            severity="info",
            message="Manual draft input cancelled in owner bot-panel.",
            payload={"draft_id": draft_id},
        )
        await self.session.commit()
