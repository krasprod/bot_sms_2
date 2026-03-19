from __future__ import annotations

from pathlib import Path

from openai import AsyncOpenAI

from app.config import Settings, get_settings


class TranscriptionError(Exception):
    """Base error for voice transcription failures."""


class TranscriptionConfigurationError(TranscriptionError):
    """Raised when transcription configuration is incomplete."""


class OpenAITranscriptionService:
    def __init__(
        self,
        settings: Settings | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.client = client

    async def transcribe_file(self, file_path: str) -> str:
        path = Path(file_path)
        if not path.is_file():
            raise TranscriptionError(f"Audio file does not exist: {file_path}")

        api_key = self.settings.openai_api_key
        if not api_key:
            raise TranscriptionConfigurationError("OPENAI_API_KEY is not configured.")

        model = self.settings.openai_transcription_model
        if not model:
            raise TranscriptionConfigurationError("OPENAI_TRANSCRIPTION_MODEL is not configured.")

        client = self.client or AsyncOpenAI(api_key=api_key)

        with path.open("rb") as audio_file:
            response = await client.audio.transcriptions.create(
                model=model,
                file=audio_file,
            )

        transcript = getattr(response, "text", None)
        if not transcript or not transcript.strip():
            raise TranscriptionError("OpenAI transcription returned empty text.")

        return transcript.strip()
