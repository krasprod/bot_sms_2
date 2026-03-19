from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from app.ai.draft_generation import (
    DraftGenerationConfigurationError,
    DraftGenerationOutput,
)
from app.models.client import Client
from app.models.dialog import Dialog
from app.models.draft import Draft
from app.models.enums import (
    ContentType,
    DraftStatus,
    MessageDirection,
    MessageSource,
    SenderType,
    TranscriptionStatus,
)
from app.models.message import Message
from app.models.style_profile import StyleProfile
from app.models.system_event import SystemEvent
from app.models.template import Template
from app.services.draft_generation import AIContextBuilder, DraftGenerationService


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1


class FakeClientRepository:
    def __init__(self, clients: list[Client]) -> None:
        self.clients = {client.id: client for client in clients}

    async def get_by_id(self, client_id: int) -> Client | None:
        return self.clients.get(client_id)


class FakeDialogRepository:
    def __init__(self, dialogs: list[Dialog]) -> None:
        self.dialogs = {dialog.id: dialog for dialog in dialogs}

    async def get_by_id(self, dialog_id: int) -> Dialog | None:
        return self.dialogs.get(dialog_id)

    async def update_active_draft(self, dialog: Dialog, *, active_draft_id: int | None) -> Dialog:
        dialog.active_draft_id = active_draft_id
        return dialog


class FakeMessageRepository:
    def __init__(self, messages: list[Message]) -> None:
        self.messages = {message.id: message for message in messages}

    async def get_by_id(self, message_id: int) -> Message | None:
        return self.messages.get(message_id)

    async def list_recent_by_dialog_id(self, *, dialog_id: int, limit: int = 20) -> list[Message]:
        items = [message for message in self.messages.values() if message.dialog_id == dialog_id]
        items.sort(key=lambda item: (item.created_at or datetime.min.replace(tzinfo=timezone.utc), item.id))
        return items[-limit:]


class FakeDraftRepository:
    def __init__(self, drafts: list[Draft] | None = None) -> None:
        initial = drafts or []
        self.drafts = {draft.id: draft for draft in initial}
        self._next_id = max(self.drafts, default=0) + 1

    async def get_by_id(self, draft_id: int) -> Draft | None:
        return self.drafts.get(draft_id)

    async def get_by_based_on_message_id(self, based_on_message_id: int) -> Draft | None:
        for draft in self.drafts.values():
            if draft.based_on_message_id == based_on_message_id:
                return draft
        return None

    async def create(
        self,
        *,
        client_id: int,
        dialog_id: int,
        based_on_message_id: int,
        status: DraftStatus,
        summary: str | None = None,
        intent: str | None = None,
        emotion: str | None = None,
        variant_1: str | None = None,
        variant_2: str | None = None,
        variant_3: str | None = None,
    ) -> Draft:
        draft = Draft(
            id=self._next_id,
            client_id=client_id,
            dialog_id=dialog_id,
            based_on_message_id=based_on_message_id,
            status=status,
            summary=summary,
            intent=intent,
            emotion=emotion,
            variant_1=variant_1,
            variant_2=variant_2,
            variant_3=variant_3,
        )
        self._next_id += 1
        self.drafts[draft.id] = draft
        return draft

    async def mark_obsolete(self, draft: Draft) -> Draft:
        draft.status = DraftStatus.OBSOLETE
        return draft


class FakeStyleProfileRepository:
    def __init__(self, style_profile: StyleProfile | None = None) -> None:
        self.style_profile = style_profile

    async def get_active(self) -> StyleProfile | None:
        return self.style_profile


class FakeTemplateRepository:
    def __init__(self, templates: list[Template] | None = None) -> None:
        self.templates = templates or []

    async def list_active(self) -> list[Template]:
        return list(self.templates)


class FakeSystemEventRepository:
    def __init__(self) -> None:
        self.events: list[SystemEvent] = []

    async def create(
        self,
        *,
        event_type: str,
        severity: str,
        message: str,
        payload: dict | None = None,
    ) -> SystemEvent:
        event = SystemEvent(
            id=len(self.events) + 1,
            event_type=event_type,
            severity=severity,
            message=message,
            payload=payload or {},
        )
        self.events.append(event)
        return event


class FakeAIGenerationService:
    def __init__(
        self,
        *,
        output: DraftGenerationOutput | None = None,
        error: Exception | None = None,
    ) -> None:
        self.output = output
        self.error = error
        self.contexts: list[dict] = []

    async def generate(self, context: dict) -> DraftGenerationOutput:
        self.contexts.append(context)
        if self.error is not None:
            raise self.error
        assert self.output is not None
        return self.output


class FakeNotificationService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[int] = []

    async def notify_draft(self, draft_id: int) -> bool:
        self.calls.append(draft_id)
        if self.error is not None:
            raise self.error
        return True


@dataclass
class Container:
    session: FakeSession
    clients: FakeClientRepository
    dialogs: FakeDialogRepository
    messages: FakeMessageRepository
    drafts: FakeDraftRepository
    style_profiles: FakeStyleProfileRepository
    templates: FakeTemplateRepository
    events: FakeSystemEventRepository


def build_message(
    *,
    message_id: int,
    client_id: int = 1,
    dialog_id: int = 1,
    content_type: ContentType = ContentType.TEXT,
    text: str | None = "Hello",
    transcription_status: TranscriptionStatus = TranscriptionStatus.NOT_NEEDED,
    transcription_text: str | None = None,
    created_at: datetime | None = None,
) -> Message:
    created_at = created_at or datetime(2026, 3, 19, 10, 0, tzinfo=timezone.utc)
    return Message(
        id=message_id,
        client_id=client_id,
        dialog_id=dialog_id,
        telegram_message_id=message_id + 1000,
        direction=MessageDirection.INCOMING,
        sender_type=SenderType.CLIENT,
        content_type=content_type,
        source=MessageSource.TELETHON,
        text=text,
        transcription_status=transcription_status,
        transcription_text=transcription_text,
        received_at=created_at,
        created_at=created_at,
    )


def build_container(
    *,
    messages: list[Message],
    drafts: list[Draft] | None = None,
    style_profile: StyleProfile | None = None,
    templates: list[Template] | None = None,
) -> Container:
    client = Client(
        id=1,
        telegram_user_id=501,
        username="client_user",
        display_name="Ivan Petrenko",
        lead_status="warm",
        notes="Asked about weekend slots",
    )
    dialog = Dialog(id=1, client_id=1, active_draft_id=None)
    return Container(
        session=FakeSession(),
        clients=FakeClientRepository([client]),
        dialogs=FakeDialogRepository([dialog]),
        messages=FakeMessageRepository(messages),
        drafts=FakeDraftRepository(drafts),
        style_profiles=FakeStyleProfileRepository(style_profile),
        templates=FakeTemplateRepository(templates),
        events=FakeSystemEventRepository(),
    )


def build_context_builder(container: Container) -> AIContextBuilder:
    return AIContextBuilder(
        client_repository=container.clients,  # type: ignore[arg-type]
        dialog_repository=container.dialogs,  # type: ignore[arg-type]
        message_repository=container.messages,  # type: ignore[arg-type]
        style_profile_repository=container.style_profiles,  # type: ignore[arg-type]
        template_repository=container.templates,  # type: ignore[arg-type]
    )


def build_service(
    container: Container,
    *,
    ai_service: FakeAIGenerationService,
    notification_service: FakeNotificationService | None = None,
) -> DraftGenerationService:
    return DraftGenerationService(
        session=container.session,
        draft_repository=container.drafts,  # type: ignore[arg-type]
        dialog_repository=container.dialogs,  # type: ignore[arg-type]
        message_repository=container.messages,  # type: ignore[arg-type]
        system_event_repository=container.events,  # type: ignore[arg-type]
        context_builder=build_context_builder(container),
        ai_generation_service=ai_service,  # type: ignore[arg-type]
        notification_service=notification_service,  # type: ignore[arg-type]
    )


def build_output() -> DraftGenerationOutput:
    return DraftGenerationOutput(
        summary="Client asks about availability.",
        intent="availability_request",
        emotion="neutral",
        variant_1="Да, есть свободные окна. На какой день вам удобнее?",
        variant_2="Есть свободное время. Напишите, пожалуйста, какой день рассматриваете.",
        variant_3="Могу подсказать по ближайшим слотам. Какой день или время вам подходят?",
    )


@pytest.mark.asyncio
async def test_valid_text_message_creates_draft_with_three_variants() -> None:
    message = build_message(message_id=1, text="Есть ли запись на завтра?")
    container = build_container(messages=[message])
    service = build_service(container, ai_service=FakeAIGenerationService(output=build_output()))

    result = await service.generate_for_message_id(1)

    assert result.status == "generated"
    assert result.draft_id == 1
    draft = container.drafts.drafts[1]
    assert draft.status == DraftStatus.NEW
    assert draft.variant_1 is not None
    assert draft.variant_2 is not None
    assert draft.variant_3 is not None
    assert container.dialogs.dialogs[1].active_draft_id == draft.id
    assert [event.event_type for event in container.events.events] == [
        "draft_generation_started",
        "draft_generated",
    ]


@pytest.mark.asyncio
async def test_valid_transcribed_voice_message_creates_draft() -> None:
    message = build_message(
        message_id=1,
        content_type=ContentType.VOICE,
        text=None,
        transcription_status=TranscriptionStatus.DONE,
        transcription_text="Подскажите, пожалуйста, цену и ближайшее время.",
    )
    container = build_container(messages=[message])
    service = build_service(container, ai_service=FakeAIGenerationService(output=build_output()))

    result = await service.generate_for_message_id(1)

    assert result.status == "generated"
    assert container.drafts.drafts[1].based_on_message_id == 1


@pytest.mark.asyncio
async def test_voice_without_successful_transcription_does_not_create_draft() -> None:
    message = build_message(
        message_id=1,
        content_type=ContentType.VOICE,
        text=None,
        transcription_status=TranscriptionStatus.PENDING,
        transcription_text=None,
    )
    container = build_container(messages=[message])
    service = build_service(container, ai_service=FakeAIGenerationService(output=build_output()))

    result = await service.generate_for_message_id(1)

    assert result.status == "skipped"
    assert result.reason == "voice_transcription_not_done"
    assert container.drafts.drafts == {}


@pytest.mark.asyncio
async def test_openai_failure_creates_failed_draft() -> None:
    message = build_message(message_id=1, text="Сколько стоит консультация?")
    container = build_container(messages=[message])
    service = build_service(
        container,
        ai_service=FakeAIGenerationService(
            error=DraftGenerationConfigurationError("OPENAI_API_KEY is not configured.")
        ),
    )

    result = await service.generate_for_message_id(1)

    assert result.status == "failed"
    draft = container.drafts.drafts[1]
    assert draft.status == DraftStatus.FAILED
    assert draft.variant_1 is None
    assert container.dialogs.dialogs[1].active_draft_id == draft.id
    assert container.events.events[-1].event_type == "draft_generation_failed"


@pytest.mark.asyncio
async def test_old_active_draft_becomes_obsolete_when_new_one_created() -> None:
    old_draft = Draft(
        id=1,
        client_id=1,
        dialog_id=1,
        based_on_message_id=99,
        status=DraftStatus.NEW,
        summary="Old",
    )
    message = build_message(message_id=2, text="Есть ли место на пятницу?")
    container = build_container(messages=[message], drafts=[old_draft])
    container.dialogs.dialogs[1].active_draft_id = old_draft.id
    service = build_service(container, ai_service=FakeAIGenerationService(output=build_output()))

    result = await service.generate_for_message_id(2)

    assert result.status == "generated"
    assert old_draft.status == DraftStatus.OBSOLETE
    assert container.dialogs.dialogs[1].active_draft_id == 2
    assert [event.event_type for event in container.events.events] == [
        "draft_generation_started",
        "old_active_draft_obsoleted",
        "draft_generated",
    ]


@pytest.mark.asyncio
async def test_context_builder_includes_recent_messages_and_optional_style_template_data() -> None:
    now = datetime(2026, 3, 19, 10, 0, tzinfo=timezone.utc)
    messages = [
        build_message(message_id=1, text="Здравствуйте", created_at=now - timedelta(minutes=10)),
        build_message(message_id=2, text="Какая цена?", created_at=now - timedelta(minutes=5)),
        build_message(
            message_id=3,
            content_type=ContentType.VOICE,
            text=None,
            transcription_status=TranscriptionStatus.DONE,
            transcription_text="И есть ли свободное время?",
            created_at=now,
        ),
    ]
    style_profile = StyleProfile(
        id=1,
        name="Warm sales",
        is_active=True,
        tone_default="friendly",
        do_rules=["be concise"],
        dont_rules=["do not push"],
        example_replies=["Спасибо за сообщение!"],
    )
    templates = [
        Template(id=1, category="faq", name="Price", text="Базовая стоимость зависит от услуги."),
    ]
    container = build_container(messages=messages, style_profile=style_profile, templates=templates)

    context = await build_context_builder(container).build_for_message(messages[-1])

    assert context is not None
    assert context["current_message"]["text"] == "И есть ли свободное время?"
    assert len(context["recent_messages"]) == 3
    assert context["client"]["display_name"] == "Ivan Petrenko"
    assert context["style_profile"]["name"] == "Warm sales"
    assert context["templates"][0]["name"] == "Price"


@pytest.mark.asyncio
async def test_repeated_generation_does_not_create_duplicate_drafts() -> None:
    message = build_message(message_id=1, text="Подскажите, есть ли запись на вечер?")
    container = build_container(messages=[message])
    ai_service = FakeAIGenerationService(output=build_output())
    service = build_service(container, ai_service=ai_service)

    first_result = await service.generate_for_message_id(1)
    second_result = await service.generate_for_message_id(1)

    assert first_result.status == "generated"
    assert second_result.status == "skipped"
    assert second_result.reason == "draft_already_exists"
    assert len(container.drafts.drafts) == 1
    assert len(ai_service.contexts) == 1
    assert container.dialogs.dialogs[1].active_draft_id == 1


@pytest.mark.asyncio
async def test_successful_generation_triggers_best_effort_bot_notification() -> None:
    message = build_message(message_id=1, text="Есть ли запись на сегодня?")
    container = build_container(messages=[message])
    notifier = FakeNotificationService()
    service = build_service(
        container,
        ai_service=FakeAIGenerationService(output=build_output()),
        notification_service=notifier,
    )

    result = await service.generate_for_message_id(1)

    assert result.status == "generated"
    assert notifier.calls == [1]


@pytest.mark.asyncio
async def test_bot_notification_failure_does_not_break_draft_generation() -> None:
    message = build_message(message_id=1, text="Сколько стоит консультация?")
    container = build_container(messages=[message])
    notifier = FakeNotificationService(error=RuntimeError("bot is unavailable"))
    service = build_service(
        container,
        ai_service=FakeAIGenerationService(output=build_output()),
        notification_service=notifier,
    )

    result = await service.generate_for_message_id(1)

    assert result.status == "generated"
    assert result.draft_id == 1
    assert notifier.calls == [1]
    assert container.events.events[-1].event_type == "bot_notification_failed"
