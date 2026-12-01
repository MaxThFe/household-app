import logging

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from pydantic import BaseModel

from app.core.auth import require_auth
from app.core.config import settings
from app.services import assistant, live

log = logging.getLogger(__name__)

router = APIRouter(prefix="/assistant", tags=["assistant"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024


class AssistantStatus(BaseModel):
    enabled: bool
    live: bool


class AssistantResponse(BaseModel):
    transcript: str
    reply: str
    actions: list[str]
    changed: bool
    audio: str  # base64 mp3, empty if speech failed


class TextCommand(BaseModel):
    text: str


@router.get("/status", response_model=AssistantStatus)
async def status():
    return AssistantStatus(enabled=assistant.enabled(), live=live.enabled())


@router.websocket("/live")
async def live_session(ws: WebSocket, user: str = ""):
    """Live voice conversation; see app.services.live for the protocol.

    Browsers can't set headers on a WebSocket, so the user comes as ?user=.
    """
    # Accepted first, so the browser sees why it is turned away.
    await ws.accept()
    if user not in (settings.user1_name, settings.user2_name):
        await ws.close(code=4401, reason="Unknown user")
        return
    if not live.enabled():
        await ws.close(code=4503, reason="Live assistant is not configured")
        return
    await live.run(ws, ws.app, user)
    try:
        await ws.close()
    except RuntimeError:
        pass  # already closed by the browser


async def _answer(request: Request, user: str, transcript: str) -> AssistantResponse:
    try:
        result = await assistant.respond(request.app, user, transcript)
    except Exception as e:
        log.exception("assistant failed")
        raise HTTPException(status_code=502, detail=f"Assistant failed: {e}")
    try:
        result.audio = await assistant.speak(result.reply)
    except Exception:
        log.exception("assistant speech failed")  # the text reply still stands
    return AssistantResponse(
        transcript=result.transcript, reply=result.reply, actions=result.actions,
        changed=result.changed, audio=result.audio,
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
