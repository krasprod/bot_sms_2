from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.repositories import (
    AuditLogRepository,
    ClientRepository,
    DialogRepository,
    DraftRepository,
    MessageRepository,
    SystemEventRepository,
)
from app.models.enums import DraftStatus
from app.services.bot_panel import BotAccessService, BotDraftService
from app.services.draft_send import SendDraftService
from app.services.draft_presentation import DraftPresentationService
from app.bot.keyboards import build_draft_card_keyboard, build_manual_input_keyboard
from app.bot.states import ManualDraftInput
from app.telethon_client.sender import TelethonSendService


@dataclass(slots=True)
class OwnerBotContext:
    session_factory: Any
    access_service: BotAccessService
    presentation_service: DraftPresentationService


def build_owner_router(context: OwnerBotContext) -> Router:
    router = Router(name="owner-bot")

    def build_bot_draft_service(session: Any) -> BotDraftService:
        return BotDraftService(
            session=session,
            client_repository=ClientRepository(session),
            dialog_repository=DialogRepository(session),
            draft_repository=DraftRepository(session),
            message_repository=MessageRepository(session),
            system_event_repository=SystemEventRepository(session),
        )

    def build_send_draft_service(session: Any) -> SendDraftService:
        return SendDraftService(
            session=session,
            draft_repository=DraftRepository(session),
            dialog_repository=DialogRepository(session),
            message_repository=MessageRepository(session),
            system_event_repository=SystemEventRepository(session),
            audit_log_repository=AuditLogRepository(session),
            telethon_send_service=TelethonSendService(),
        )

    async def refresh_draft_card(callback: CallbackQuery, draft_id: int) -> bool:
        if callback.message is None:
            return False

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            draft = await service.get_draft(draft_id)
            if draft is None:
                return False

            await callback.message.edit_text(
                context.presentation_service.format_draft_card(draft),
                reply_markup=build_draft_card_keyboard(draft.id),
            )
            await service.record_draft_viewed(draft)
            return True

    def render_draft_action_error(reason: str | None) -> str:
        mapping = {
            "draft_not_found": "Черновик не найден.",
            "draft_not_selectable": "Этот черновик больше нельзя изменять.",
            "draft_not_editable": "Этот черновик больше нельзя редактировать.",
            "draft_not_cancellable": "Этот черновик уже нельзя отменить.",
            "variant_unavailable": "У черновика нет текста для выбранного варианта.",
            "empty_manual_text": "Пустой текст сохранить нельзя.",
            "already_sent": "Черновик уже отправлен.",
            "draft_obsolete": "Черновик устарел и не может быть отправлен.",
            "draft_cancelled": "Черновик отменен и не может быть отправлен.",
            "empty_send_text": "Нет текста для отправки.",
            "invalid_dialog_state": "Не удалось определить клиента для отправки.",
            "send_failed": "Отправка не удалась, попробуйте позже.",
        }
        return mapping.get(reason, "Действие недоступно.")

    @router.message(CommandStart())
    async def start_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        await message.answer(
            "Бот показывает active drafts, варианты ответа, позволяет выбрать вариант, "
            "ввести manual text и отправить выбранный текст клиенту."
        )

    @router.message(Command("help"))
    async def help_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        await message.answer(
            "\n".join(
                [
                    "/start — кратко о боте",
                    "/active — активные drafts",
                    "/drafts — последние drafts",
                    "/clients — недавние клиенты",
                    "/history — как открыть историю",
                    "/help — эта справка",
                ]
            )
        )

    @router.message(Command("active"))
    async def active_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            drafts = await service.list_active_drafts(limit=10)
            if not drafts:
                await message.answer("Активных drafts пока нет.")
                return

            for draft in drafts:
                await message.answer(
                    context.presentation_service.format_draft_card(draft),
                    reply_markup=build_draft_card_keyboard(draft.id),
                )
                await service.record_draft_viewed(draft)

    @router.message(Command("drafts"))
    async def drafts_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            drafts = await service.list_recent_drafts(limit=10)
            if not drafts:
                await message.answer("Drafts пока нет.")
                return

            for draft in drafts:
                await message.answer(
                    context.presentation_service.format_draft_card(draft),
                    reply_markup=build_draft_card_keyboard(draft.id),
                )
                await service.record_draft_viewed(draft)

    @router.message(Command("clients"))
    async def clients_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            clients = await service.list_recent_clients(limit=10)
            await message.answer(context.presentation_service.format_clients_list(clients))

    @router.message(Command("history"))
    async def history_command(message: Message) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        await message.answer("Откройте draft и нажмите кнопку «История».")

    @router.callback_query(F.data.startswith("draft:select:"))
    async def select_variant_callback(callback: CallbackQuery) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        _, _, draft_id_raw, variant_raw = (callback.data or "").split(":")
        draft_id = int(draft_id_raw)
        variant_number = int(variant_raw)

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            result = await service.select_variant(draft_id, variant_number)
            if result.status != "selected" or result.draft is None:
                await callback.answer(render_draft_action_error(result.reason), show_alert=True)
                return

            if callback.message is not None:
                await callback.message.edit_text(
                    context.presentation_service.format_draft_card(result.draft),
                    reply_markup=build_draft_card_keyboard(result.draft.id),
                )
            await callback.answer("Вариант выбран")

    @router.callback_query(F.data.startswith("draft:manual:"))
    async def manual_input_callback(callback: CallbackQuery, state: FSMContext) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            draft = await service.get_draft(draft_id)
            if draft is None:
                await callback.answer("Draft не найден", show_alert=True)
                return

            if draft.status in {DraftStatus.OBSOLETE, DraftStatus.SENT, DraftStatus.CANCELLED}:
                await callback.answer("Draft недоступен для ручного ввода", show_alert=True)
                return

        await state.set_state(ManualDraftInput.waiting_for_text)
        await state.update_data(draft_id=draft_id)
        if callback.message is not None:
            await callback.message.answer(
                "Отправьте manual text следующим сообщением.",
                reply_markup=build_manual_input_keyboard(draft_id),
            )
        await callback.answer()

    @router.callback_query(F.data.startswith("manual:cancel:"))
    async def cancel_manual_input_callback(callback: CallbackQuery, state: FSMContext) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        await state.clear()

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            await service.record_manual_input_cancelled(draft_id)
            draft = await service.get_draft(draft_id)

        if callback.message is not None:
            if draft is not None:
                await callback.message.answer(
                    context.presentation_service.format_draft_card(draft),
                    reply_markup=build_draft_card_keyboard(draft.id),
                )
            else:
                await callback.message.answer("Ввод вручную отменен.")
        await callback.answer("Ввод отменен")

    @router.message(ManualDraftInput.waiting_for_text, F.text)
    async def manual_text_message(message: Message, state: FSMContext) -> None:
        if not await context.access_service.ensure_message_access(message):
            return

        if message.text and message.text.startswith("/"):
            return

        state_data = await state.get_data()
        draft_id = state_data.get("draft_id")
        if draft_id is None:
            await state.clear()
            await message.answer("Нет активного draft для ручного ввода.")
            return

        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            result = await service.save_manual_text(int(draft_id), message.text or "")
            if result.status != "saved" or result.draft is None:
                await message.answer(render_draft_action_error(result.reason))
                return

            await state.clear()
            await message.answer(
                context.presentation_service.format_draft_card(result.draft),
                reply_markup=build_draft_card_keyboard(result.draft.id),
            )

    @router.callback_query(F.data.startswith("draft:history:"))
    async def history_callback(callback: CallbackQuery) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            draft, messages = await service.get_history(draft_id, limit=12)
            if draft is None:
                await callback.answer("Draft не найден", show_alert=True)
                return

            if callback.message is not None:
                await callback.message.answer(
                    context.presentation_service.format_history(draft, messages)
                )
        await callback.answer()

    @router.callback_query(F.data.startswith("draft:refresh:"))
    async def refresh_callback(callback: CallbackQuery) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        refreshed = await refresh_draft_card(callback, draft_id)
        if not refreshed:
            await callback.answer("Draft не найден", show_alert=True)
            return
        await callback.answer("Карточка обновлена")

    @router.callback_query(F.data.startswith("draft:cancel:"))
    async def cancel_draft_callback(callback: CallbackQuery) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        async with context.session_factory() as session:
            service = build_bot_draft_service(session)
            result = await service.cancel_draft(draft_id)
            if result.status not in {"cancelled", "blocked"} or result.draft is None:
                await callback.answer(render_draft_action_error(result.reason), show_alert=True)
                return

            if callback.message is not None:
                await callback.message.edit_text(
                    context.presentation_service.format_draft_card(result.draft),
                    reply_markup=build_draft_card_keyboard(result.draft.id),
                )
            await callback.answer(
                "Draft отменен" if result.status == "cancelled" else "Отмена недоступна",
                show_alert=result.status != "cancelled",
            )

    @router.callback_query(F.data.startswith("draft:send:"))
    async def send_draft_callback(callback: CallbackQuery) -> None:
        if not await context.access_service.ensure_callback_access(callback):
            return

        draft_id = int((callback.data or "").split(":")[2])
        async with context.session_factory() as session:
            send_service = build_send_draft_service(session)
            result = await send_service.send_draft(draft_id)

            if result.draft is not None and callback.message is not None:
                await callback.message.edit_text(
                    context.presentation_service.format_draft_card(result.draft),
                    reply_markup=build_draft_card_keyboard(result.draft.id),
                )

            if result.status == "sent":
                await callback.answer("Сообщение отправлено клиенту")
                return

            if result.status == "failed":
                await callback.answer(render_draft_action_error(result.reason), show_alert=True)
                return

            await callback.answer(render_draft_action_error(result.reason), show_alert=True)

    return router
