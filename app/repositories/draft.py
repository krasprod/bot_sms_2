from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.dialog import Dialog
from app.models.draft import Draft
from app.models.enums import DraftStatus


class DraftRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, draft_id: int) -> Draft | None:
        result = await self.session.execute(select(Draft).where(Draft.id == draft_id))
        return result.scalar_one_or_none()

    async def get_by_id_with_details(self, draft_id: int) -> Draft | None:
        result = await self.session.execute(
            select(Draft)
            .where(Draft.id == draft_id)
            .options(
                selectinload(Draft.client),
                selectinload(Draft.based_on_message),
            )
        )
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, draft_id: int) -> Draft | None:
        result = await self.session.execute(
            select(Draft)
            .where(Draft.id == draft_id)
            .with_for_update()
            .options(
                selectinload(Draft.client),
                selectinload(Draft.based_on_message),
            )
        )
        return result.scalar_one_or_none()

    async def get_by_based_on_message_id(self, based_on_message_id: int) -> Draft | None:
        result = await self.session.execute(
            select(Draft).where(Draft.based_on_message_id == based_on_message_id)
        )
        return result.scalar_one_or_none()

    async def list_active(self, *, limit: int = 10) -> list[Draft]:
        result = await self.session.execute(
            select(Draft)
            .join(Dialog, Dialog.active_draft_id == Draft.id)
            .options(
                selectinload(Draft.client),
                selectinload(Draft.based_on_message),
            )
            .order_by(Dialog.last_message_at.desc().nullslast(), Draft.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_recent(self, *, limit: int = 10) -> list[Draft]:
        result = await self.session.execute(
            select(Draft)
            .options(
                selectinload(Draft.client),
                selectinload(Draft.based_on_message),
            )
            .order_by(Draft.created_at.desc(), Draft.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def create(
        self,
        *,
        client_id: int,
        dialog_id: int,
        based_on_message_id: int,
        status: DraftStatus,
        summary: str | None = None,
        intent: str | None = None,
        emotion: str | None = None,
        variant_1: str | None = None,
        variant_2: str | None = None,
        variant_3: str | None = None,
    ) -> Draft:
        draft = Draft(
            client_id=client_id,
            dialog_id=dialog_id,
            based_on_message_id=based_on_message_id,
            status=status,
            summary=summary,
            intent=intent,
            emotion=emotion,
            variant_1=variant_1,
            variant_2=variant_2,
            variant_3=variant_3,
            selected_variant_number=None,
            selected_variant_text=None,
            last_rewrite_mode=None,
            manual_override_text=None,
            sent_message_id=None,
            sent_at=None,
        )
        self.session.add(draft)
        await self.session.flush()
        return draft

    async def mark_obsolete(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.OBSOLETE
        await self.session.flush()
        return draft

    async def select_variant(
        self,
        draft: Draft,
        *,
        variant_number: int,
        selected_text: str,
    ) -> Draft:
        draft.selected_variant_number = variant_number
        draft.selected_variant_text = selected_text
        draft.manual_override_text = None
        if draft.status == DraftStatus.NEW:
            draft.status = DraftStatus.SELECTED
        elif draft.status == DraftStatus.REWRITTEN:
            draft.status = DraftStatus.SELECTED
        await self.session.flush()
        return draft

    async def save_manual_text(self, draft: Draft, *, manual_text: str) -> Draft:
        draft.manual_override_text = manual_text
        draft.selected_variant_number = None
        draft.selected_variant_text = manual_text
        if draft.status in {DraftStatus.NEW, DraftStatus.REWRITTEN, DraftStatus.FAILED}:
            draft.status = DraftStatus.SELECTED
        await self.session.flush()
        return draft

    async def cancel(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.CANCELLED
        await self.session.flush()
        return draft

    async def mark_sent(
        self,
        draft: Draft,
        *,
        sent_message_id: int,
        sent_at: datetime,
    ) -> Draft:
        draft.status = DraftStatus.SENT
        draft.sent_message_id = sent_message_id
        draft.sent_at = sent_at
        await self.session.flush()
        return draft

    async def mark_send_failed(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.SEND_FAILED
        await self.session.flush()
        return draft
