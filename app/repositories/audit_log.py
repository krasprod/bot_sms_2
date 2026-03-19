from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog


class AuditLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        entity_type: str,
        entity_id: int,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> AuditLog:
        audit_log = AuditLog(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            payload=payload or {},
        )
        self.session.add(audit_log)
        await self.session.flush()
        return audit_log
