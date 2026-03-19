from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.system_event import SystemEvent


class SystemEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        event_type: str,
        severity: str,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> SystemEvent:
        system_event = SystemEvent(
            event_type=event_type,
            severity=severity,
            message=message,
            payload=payload or {},
        )
        self.session.add(system_event)
        await self.session.flush()
        return system_event
