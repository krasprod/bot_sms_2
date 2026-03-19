from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from app.config import Settings
from app.media import cleanup_old_media


def test_cleanup_helper_does_not_delete_fresh_media_unexpectedly() -> None:
    with TemporaryDirectory() as temp_dir:
        media_dir = Path(temp_dir) / "voice" / "1"
        media_dir.mkdir(parents=True, exist_ok=True)
        fresh_file = media_dir / "fresh.ogg"
        fresh_file.write_bytes(b"voice")

        now = datetime(2026, 3, 19, 15, 0, tzinfo=timezone.utc)
        fresh_timestamp = (now - timedelta(hours=1)).timestamp()
        old_timestamp = (now - timedelta(hours=72)).timestamp()

        old_file = media_dir / "old.ogg"
        old_file.write_bytes(b"voice")

        fresh_file.touch()
        old_file.touch()
        old_file_path = str(old_file)
        fresh_file_path = str(fresh_file)
        import os

        os.utime(fresh_file_path, (fresh_timestamp, fresh_timestamp))
        os.utime(old_file_path, (old_timestamp, old_timestamp))

        settings = Settings(media_temp_dir=temp_dir)
        result = cleanup_old_media(settings=settings, ttl_hours=24, now=now)

        assert result.deleted_files == 1
        assert old_file.exists() is False
        assert fresh_file.exists() is True
