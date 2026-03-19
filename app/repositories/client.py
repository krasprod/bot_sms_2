from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.client import Client


class ClientRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, client_id: int) -> Client | None:
        result = await self.session.execute(select(Client).where(Client.id == client_id))
        return result.scalar_one_or_none()

    async def get_by_telegram_user_id(self, telegram_user_id: int) -> Client | None:
        result = await self.session.execute(
            select(Client).where(Client.telegram_user_id == telegram_user_id)
        )
        return result.scalar_one_or_none()

    async def list_recent(self, *, limit: int = 10) -> list[Client]:
        result = await self.session.execute(
            select(Client)
            .order_by(Client.last_incoming_at.desc().nullslast(), Client.updated_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def create(
        self,
        *,
        telegram_user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        display_name: str,
        last_incoming_at: datetime,
    ) -> Client:
        client = Client(
            telegram_user_id=telegram_user_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            display_name=display_name,
            last_incoming_at=last_incoming_at,
        )
        self.session.add(client)
        await self.session.flush()
        return client

    async def update_from_inbound(
        self,
        client: Client,
        *,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        display_name: str,
        last_incoming_at: datetime,
    ) -> Client:
        client.username = username
        client.first_name = first_name
        client.last_name = last_name
        client.display_name = display_name
        client.last_incoming_at = last_incoming_at
        await self.session.flush()
        return client
