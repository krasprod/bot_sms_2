from __future__ import annotations


def prepare_audio_for_transcription(media_path: str) -> str:
    """Return a path ready for transcription.

    The MVP currently uses the original Telegram voice file as-is.
    """

    return media_path
