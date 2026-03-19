from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError, field_validator

from app.config import Settings, get_settings


INTENT_CATEGORIES = (
    "price_request",
    "availability_request",
    "booking_request",
    "follow_up",
    "objection",
    "general_question",
    "unclear",
    "other",
)

SYSTEM_PROMPT = """You generate reply drafts for a personal Telegram assistant.
Return only valid JSON with keys: summary, intent, emotion, variant_1, variant_2, variant_3.
Rules:
- intent must be one of: price_request, availability_request, booking_request, follow_up, objection, general_question, unclear, other
- keep reply variants short, natural, and suitable for Telegram
- do not invent facts, prices, availability, or promises
- if context is insufficient, it is acceptable to ask one concise clarifying question
- variants should be meaningfully different in wording or angle
"""


class DraftGenerationError(Exception):
    """Base error for draft generation failures."""


class DraftGenerationConfigurationError(DraftGenerationError):
    """Raised when draft generation configuration is incomplete."""


class DraftGenerationOutput(BaseModel):
    summary: str
    intent: Literal[
        "price_request",
        "availability_request",
        "booking_request",
        "follow_up",
        "objection",
        "general_question",
        "unclear",
        "other",
    ]
    emotion: str
    variant_1: str
    variant_2: str
    variant_3: str

    @field_validator("summary", "emotion", "variant_1", "variant_2", "variant_3", mode="before")
    @classmethod
    def _normalize_non_empty_text(cls, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("value must not be empty")
        return text

    @field_validator("intent", mode="before")
    @classmethod
    def _normalize_intent(cls, value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in INTENT_CATEGORIES:
            return "other"
        return normalized


class OpenAIDraftGenerationService:
    def __init__(
        self,
        settings: Settings | None = None,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.client = client

    async def generate(self, context: Mapping[str, Any]) -> DraftGenerationOutput:
        api_key = self.settings.openai_api_key
        if not api_key:
            raise DraftGenerationConfigurationError("OPENAI_API_KEY is not configured.")

        model = self.settings.openai_model
        if not model:
            raise DraftGenerationConfigurationError("OPENAI_MODEL is not configured.")

        client = self.client or AsyncOpenAI(api_key=api_key)

        try:
            response = await client.chat.completions.create(
                model=model,
                temperature=0.4,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": self._serialize_context(context)},
                ],
            )
            content = response.choices[0].message.content if response.choices else None
            if not content:
                raise DraftGenerationError("OpenAI returned an empty response.")

            payload = json.loads(content)
            return DraftGenerationOutput.model_validate(payload)
        except DraftGenerationError:
            raise
        except (json.JSONDecodeError, ValidationError) as exc:
            raise DraftGenerationError(
                "OpenAI returned invalid draft generation payload."
            ) from exc
        except Exception as exc:
            raise DraftGenerationError("OpenAI draft generation request failed.") from exc

    @staticmethod
    def _serialize_context(context: Mapping[str, Any]) -> str:
        return (
            "Generate Telegram reply drafts using the following context.\n"
            "Return JSON only.\n\n"
            f"{json.dumps(dict(context), ensure_ascii=False, indent=2)}"
        )
