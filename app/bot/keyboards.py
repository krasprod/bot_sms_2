from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def build_draft_card_keyboard(draft_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Вариант 1",
                    callback_data=f"draft:select:{draft_id}:1",
                ),
                InlineKeyboardButton(
                    text="Вариант 2",
                    callback_data=f"draft:select:{draft_id}:2",
                ),
                InlineKeyboardButton(
                    text="Вариант 3",
                    callback_data=f"draft:select:{draft_id}:3",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Написать вручную",
                    callback_data=f"draft:manual:{draft_id}",
                ),
                InlineKeyboardButton(
                    text="История",
                    callback_data=f"draft:history:{draft_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Отправить клиенту",
                    callback_data=f"draft:send:{draft_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Обновить карточку",
                    callback_data=f"draft:refresh:{draft_id}",
                ),
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=f"draft:cancel:{draft_id}",
                ),
            ],
        ]
    )


def build_manual_input_keyboard(draft_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Отмена",
                    callback_data=f"manual:cancel:{draft_id}",
                )
            ]
        ]
    )
