from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.media.exceptions import MediaStorageError


class LocalVoiceMediaStorage:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.base_dir = Path(self.settings.media_temp_dir).expanduser().resolve()

    async def store_voice(
        self,
        *,
        media_handle: Any,
        client_id: int,
        telegram_message_id: int,
    ) -> str:
        target_dir = self.base_dir / "voice" / str(client_id)
        target_dir.mkdir(parents=True, exist_ok=True)

        suffix = self._resolve_suffix(media_handle)
        target_path = target_dir / f"{telegram_message_id}{suffix}"

        try:
            stored_path = await media_handle.download_media(file=str(target_path))
        except Exception as exc:  # pragma: no cover - defensive wrapper around Telethon
            raise MediaStorageError("Failed to download Telegram voice media.") from exc

        if not stored_path:
            raise MediaStorageError("Telethon returned an empty path for downloaded voice media.")

        return str(Path(stored_path).resolve())

    @staticmethod
    def _resolve_suffix(media_handle: Any) -> str:
        file_object = getattr(media_handle, "file", None)
        extension = getattr(file_object, "ext", None)
        if extension:
            return extension
        return ".ogg"
