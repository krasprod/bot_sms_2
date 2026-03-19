from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.style_profile import StyleProfile


class StyleProfileRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active(self) -> StyleProfile | None:
        result = await self.session.execute(
            select(StyleProfile)
            .where(StyleProfile.is_active.is_(True))
            .order_by(StyleProfile.updated_at.desc(), StyleProfile.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()
