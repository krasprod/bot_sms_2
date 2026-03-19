from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class ManualDraftInput(StatesGroup):
    waiting_for_text = State()
