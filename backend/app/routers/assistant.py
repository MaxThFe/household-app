import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.auth import require_auth
from app.services import assistant

log = logging.getLogger(__name__)

router = APIRouter(prefix="/assistant", tags=["assistant"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024


class AssistantStatus(BaseModel):
    enabled: bool


class AssistantResponse(BaseModel):
    transcript: str
    reply: str
    actions: list[str]
    changed: bool


class TextCommand(BaseModel):
    text: str


@router.get("/status", response_model=AssistantStatus)
async def status():
    return AssistantStatus(enabled=assistant.enabled())


async def _answer(request: Request, user: str, transcript: str) -> AssistantResponse:
    try:
        result = await assistant.respond(request.app, user, transcript)
    except Exception as e:
        log.exception("assistant failed")
        raise HTTPException(status_code=502, detail=f"Assistant failed: {e}")
    return AssistantResponse(
        transcript=result.transcript, reply=result.reply, actions=result.actions,
        changed=result.changed,
    )


@router.post("", response_model=AssistantResponse)
async def voice_command(request: Request, user: str = Depends(require_auth)):
    """Takes the recorded audio as the raw request body."""
    if not assistant.enabled():
        raise HTTPException(status_code=503, detail="Assistant is not configured")
    audio = await request.body()
    if not audio:
        raise HTTPException(status_code=400, detail="No audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Recording too long")
    content_type = request.headers.get("content-type", "audio/webm").split(";")[0]
    extension = content_type.split("/")[-1] or "webm"
    try:
        transcript = await assistant.transcribe(audio, f"command.{extension}", content_type)
    except Exception as e:
        log.exception("assistant transcription failed")
        raise HTTPException(status_code=502, detail=f"Speech recognition failed: {e}")
    return await _answer(request, user, transcript)


@router.post("/text", response_model=AssistantResponse)
async def text_command(body: TextCommand, request: Request, user: str = Depends(require_auth)):
    """The same assistant without the microphone, for testing."""
    if not assistant.enabled():
        raise HTTPException(status_code=503, detail="Assistant is not configured")
    return await _answer(request, user, body.text.strip())


class SpeechRequest(BaseModel):
    text: str


@router.post("/speech")
async def speech(body: SpeechRequest, _=Depends(require_auth)):
    """Speaks the reply as raw PCM, streamed so playback starts on the first chunk."""
    if not assistant.enabled():
        raise HTTPException(status_code=503, detail="Assistant is not configured")
    return StreamingResponse(
        assistant.stream_speech(body.text[:500]),
        media_type="application/octet-stream",
        headers={
            "X-Sample-Rate": str(assistant.SPEECH_SAMPLE_RATE),
            "X-Accel-Buffering": "no",  # nginx passes chunks on as they come
            "Cache-Control": "no-cache",
        },
    )
