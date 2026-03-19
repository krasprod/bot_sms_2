from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from telethon import TelegramClient
from telethon.sessions import StringSession

from app.config import Settings, get_settings


class TelethonSendError(Exception):
    """Base error for outbound Telethon send failures."""


class TelethonSendConfigurationError(TelethonSendError):
    """Raised when outbound Telethon configuration is incomplete."""


@dataclass(slots=True)
class TelethonSendResult:
    telegram_message_id: int
    sent_text: str
    sent_at: Any
    raw_payload: dict[str, Any]


class TelethonSendService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def send_text(self, *, telegram_user_id: int, text: str) -> TelethonSendResult:
        client = TelegramClient(
            StringSession(self._require_session_string()),
            self._require_api_id(),
            self._require_api_hash(),
        )

        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise TelethonSendConfigurationError("Telethon session is not authorized.")

            result = await client.send_message(entity=telegram_user_id, message=text)
        except Exception as exc:
            if isinstance(exc, TelethonSendError):
                raise
            raise TelethonSendError("Telethon outbound send failed.") from exc
        finally:
            await client.disconnect()

        telegram_message_id = getattr(result, "id", None)
        if telegram_message_id is None:
            raise TelethonSendError("Telethon send did not return a message id.")

        sent_at = getattr(result, "date", None)
        raw_payload = {
            "telegram_message_id": telegram_message_id,
            "peer_id": str(getattr(result, "peer_id", "")),
            "date": sent_at.isoformat() if sent_at is not None else None,
            "text": getattr(result, "message", None),
            "out": getattr(result, "out", None),
        }
        return TelethonSendResult(
            telegram_message_id=telegram_message_id,
            sent_text=getattr(result, "message", text),
            sent_at=sent_at,
            raw_payload=raw_payload,
        )

    def _require_api_id(self) -> int:
        if self.settings.telegram_api_id is None:
            raise TelethonSendConfigurationError("TELEGRAM_API_ID is not configured.")
        return self.settings.telegram_api_id

    def _require_api_hash(self) -> str:
        if not self.settings.telegram_api_hash:
            raise TelethonSendConfigurationError("TELEGRAM_API_HASH is not configured.")
        return self.settings.telegram_api_hash

    def _require_session_string(self) -> str:
        if not self.settings.telethon_session_string:
            raise TelethonSendConfigurationError("TELETHON_SESSION_STRING is not configured.")
        return self.settings.telethon_session_string
