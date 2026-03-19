from __future__ import annotations

from typing import Any

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import Settings, get_settings
from app.db import AsyncSessionFactory
from app.logging import get_logger
from app.repositories.draft import DraftRepository
from app.repositories.system_event import SystemEventRepository
from app.services.draft_presentation import DraftPresentationService
from app.bot.keyboards import build_draft_card_keyboard


logger = get_logger(__name__)


class BotNotificationService:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        bot: Bot | None = None,
        session_factory: Any = AsyncSessionFactory,
        presentation_service: DraftPresentationService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.bot = bot
        self.session_factory = session_factory
        self.presentation_service = presentation_service or DraftPresentationService()

    async def notify_draft(self, draft_id: int) -> bool:
        if not self.settings.bot_token or self.settings.owner_telegram_id is None:
            await self._record_event(
                event_type="bot_notification_failed",
                severity="warning",
                message="Bot notification skipped: bot credentials are not configured.",
                payload={"draft_id": draft_id, "reason": "missing_bot_credentials"},
            )
            return False

        async with self.session_factory() as session:
            draft = await DraftRepository(session).get_by_id_with_details(draft_id)

        if draft is None:
            await self._record_event(
                event_type="bot_notification_failed",
                severity="error",
                message="Bot notification failed: draft not found.",
                payload={"draft_id": draft_id, "reason": "draft_not_found"},
            )
            return False

        created_bot = False
        bot = self.bot
        if bot is None:
            bot = Bot(
                token=self.settings.bot_token,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
            created_bot = True

        try:
            await bot.send_message(
                chat_id=self.settings.owner_telegram_id,
                text=self.presentation_service.format_draft_card(draft),
                reply_markup=build_draft_card_keyboard(draft.id),
            )
        except Exception as exc:
            logger.exception("bot notification failed", extra={"draft_id": draft_id})
            await self._record_event(
                event_type="bot_notification_failed",
                severity="error",
                message="Bot notification failed while sending draft card.",
                payload={"draft_id": draft_id, "error": str(exc)},
            )
            if created_bot:
                await bot.session.close()
            return False

        await self._record_event(
            event_type="bot_notification_sent",
            severity="info",
            message="Bot notification sent for generated draft.",
            payload={"draft_id": draft_id, "owner_telegram_id": self.settings.owner_telegram_id},
        )
        if created_bot:
            await bot.session.close()
        return True

    async def _record_event(
        self,
        *,
        event_type: str,
        severity: str,
        message: str,
        payload: dict[str, Any],
    ) -> None:
        async with self.session_factory() as session:
            repository = SystemEventRepository(session)
            await repository.create(
                event_type=event_type,
                severity=severity,
                message=message,
                payload=payload,
            )
            await session.commit()
