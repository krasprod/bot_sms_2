from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.template import Template


class TemplateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_active(self) -> list[Template]:
        result = await self.session.execute(
            select(Template)
            .where(Template.is_active.is_(True))
            .order_by(Template.category.asc(), Template.name.asc(), Template.id.asc())
        )
        return list(result.scalars().all())
