from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import OpenAIDraftGenerationService, OpenAITranscriptionService
from app.db import get_db_session
from app.repositories import (
    ClientRepository,
    DialogRepository,
    DraftRepository,
    MessageRepository,
    StyleProfileRepository,
    SystemEventRepository,
    TemplateRepository,
)
from app.services import (
    AIContextBuilder,
    BotNotificationService,
    DraftGenerationService,
    VoiceTranscriptionService,
)


router = APIRouter(tags=["messages"])


def map_transcription_error(reason: str | None) -> str:
    mapping = {
        "message_not_found": "message not found",
        "not_voice_message": "message is not a voice message",
        "missing_media_path": "media file missing for retry",
        "missing_media_file": "media file missing for retry",
        "already_transcribed": "transcription already completed",
    }
    return mapping.get(reason, reason or "transcription request failed")


def build_draft_generation_service(session: AsyncSession) -> DraftGenerationService:
    client_repository = ClientRepository(session)
    dialog_repository = DialogRepository(session)
    message_repository = MessageRepository(session)
    system_event_repository = SystemEventRepository(session)
    return DraftGenerationService(
        session=session,
        draft_repository=DraftRepository(session),
        dialog_repository=dialog_repository,
        message_repository=message_repository,
        system_event_repository=system_event_repository,
        context_builder=AIContextBuilder(
            client_repository=client_repository,
            dialog_repository=dialog_repository,
            message_repository=message_repository,
            style_profile_repository=StyleProfileRepository(session),
            template_repository=TemplateRepository(session),
        ),
        ai_generation_service=OpenAIDraftGenerationService(),
        notification_service=BotNotificationService(),
    )


def build_voice_transcription_service(session: AsyncSession) -> VoiceTranscriptionService:
    return VoiceTranscriptionService(
        session=session,
        message_repository=MessageRepository(session),
        system_event_repository=SystemEventRepository(session),
        transcription_service=OpenAITranscriptionService(),
        draft_generation_service=build_draft_generation_service(session),
    )


@router.post("/messages/{message_id}/transcribe")
async def transcribe_message(
    message_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str | int | None]:
    service = build_voice_transcription_service(session)
    result = await service.transcribe_message_by_id(message_id, retry=False)

    if result.status == "error":
        error_code = status.HTTP_404_NOT_FOUND if result.reason == "message_not_found" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=error_code, detail=map_transcription_error(result.reason))

    if result.status == "blocked" or result.reason in {"missing_media_path", "missing_media_file"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=map_transcription_error(result.reason),
        )

    return {
        "message_id": result.message_id,
        "status": result.status,
        "reason": result.reason,
        "transcription_status": result.transcription_status,
        "transcription_text": result.transcription_text,
    }


@router.post("/messages/{message_id}/retry-transcription")
async def retry_transcribe_message(
    message_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str | int | None]:
    service = build_voice_transcription_service(session)
    result = await service.transcribe_message_by_id(message_id, retry=True)

    if result.status == "error":
        error_code = status.HTTP_404_NOT_FOUND if result.reason == "message_not_found" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=error_code, detail=map_transcription_error(result.reason))

    if result.status == "blocked" or result.reason in {"missing_media_path", "missing_media_file"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=map_transcription_error(result.reason),
        )

    return {
        "message_id": result.message_id,
        "status": result.status,
        "reason": result.reason,
        "transcription_status": result.transcription_status,
        "transcription_text": result.transcription_text,
    }
