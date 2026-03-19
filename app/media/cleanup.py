from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import Settings, get_settings


@dataclass(slots=True)
class MediaCleanupResult:
    deleted_files: int
    deleted_directories: int


def cleanup_old_media(
    *,
    settings: Settings | None = None,
    ttl_hours: int = 24,
    now: datetime | None = None,
) -> MediaCleanupResult:
    effective_settings = settings or get_settings()
    base_dir = Path(effective_settings.media_temp_dir).expanduser().resolve()
    if not base_dir.exists():
        return MediaCleanupResult(deleted_files=0, deleted_directories=0)

    current_time = now or datetime.now(timezone.utc)
    cutoff = current_time - timedelta(hours=ttl_hours)
    deleted_files = 0
    deleted_directories = 0

    for path in sorted(base_dir.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if path.is_file():
            modified_at = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            if modified_at < cutoff:
                path.unlink(missing_ok=True)
                deleted_files += 1
            continue

        if path.is_dir() and path != base_dir:
            try:
                path.rmdir()
            except OSError:
                continue
            deleted_directories += 1

    return MediaCleanupResult(
        deleted_files=deleted_files,
        deleted_directories=deleted_directories,
    )
