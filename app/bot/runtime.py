from __future__ import annotations

from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.handlers import OwnerBotContext, build_owner_router
from app.config import Settings, get_settings
from app.db import AsyncSessionFactory
from app.logging import configure_logging, get_logger
from app.repositories.system_event import SystemEventRepository
from app.services.bot_panel import BotAccessService
from app.services.draft_presentation import DraftPresentationService


logger = get_logger(__name__)


@dataclass(slots=True)
class BotCredentials:
    bot_token: str
    owner_telegram_id: int


class OwnerBotWorker:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def run(self) -> None:
        configure_logging(service_name="owner-bot")
        credentials = self._require_credentials()

        bot = Bot(
            token=credentials.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        dispatcher = Dispatcher(storage=MemoryStorage())
        dispatcher.include_router(
            build_owner_router(
                OwnerBotContext(
                    session_factory=AsyncSessionFactory,
                    access_service=BotAccessService(
                        session_factory=AsyncSessionFactory,
                        owner_telegram_id=credentials.owner_telegram_id,
                    ),
                    presentation_service=DraftPresentationService(),
                )
            )
        )

        await self._record_bot_started_event()
        logger.info("owner bot started")

        try:
            await dispatcher.start_polling(
                bot,
                allowed_updates=dispatcher.resolve_used_update_types(),
            )
        finally:
            logger.info("owner bot shutting down")
            await bot.session.close()

    def _require_credentials(self) -> BotCredentials:
        missing_fields: list[str] = []
        if not self.settings.bot_token:
            missing_fields.append("BOT_TOKEN")
        if self.settings.owner_telegram_id is None:
            missing_fields.append("OWNER_TELEGRAM_ID")

        if missing_fields:
            message = "Missing required bot settings: " + ", ".join(missing_fields)
            logger.error(message)
            raise RuntimeError(message)

        return BotCredentials(
            bot_token=self.settings.bot_token,
            owner_telegram_id=self.settings.owner_telegram_id,
        )

    async def _record_bot_started_event(self) -> None:
        async with AsyncSessionFactory() as session:
            repository = SystemEventRepository(session)
            await repository.create(
                event_type="bot_started",
                severity="info",
                message="Owner bot-panel started.",
                payload={"service": "owner-bot"},
            )
            await session.commit()
