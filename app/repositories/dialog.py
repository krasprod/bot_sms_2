from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dialog import Dialog


class DialogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, dialog_id: int) -> Dialog | None:
        result = await self.session.execute(select(Dialog).where(Dialog.id == dialog_id))
        return result.scalar_one_or_none()

    async def get_by_client_id(self, client_id: int) -> Dialog | None:
        result = await self.session.execute(select(Dialog).where(Dialog.client_id == client_id))
        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        client_id: int,
        last_message_at: datetime,
        last_message_preview: str,
    ) -> Dialog:
        dialog = Dialog(
            client_id=client_id,
            last_message_at=last_message_at,
            last_message_preview=last_message_preview,
            unread_count=1,
        )
        self.session.add(dialog)
        await self.session.flush()
        return dialog

    async def update_from_inbound(
        self,
        dialog: Dialog,
        *,
        last_message_at: datetime,
        last_message_preview: str,
    ) -> Dialog:
        dialog.last_message_at = last_message_at
        dialog.last_message_preview = last_message_preview
        dialog.unread_count += 1
        await self.session.flush()
        return dialog

    async def update_active_draft(self, dialog: Dialog, *, active_draft_id: int | None) -> Dialog:
        dialog.active_draft_id = active_draft_id
        await self.session.flush()
        return dialog
