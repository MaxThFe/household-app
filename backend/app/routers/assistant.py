from fastapi import APIRouter, HTTPException, Response, WebSocket
from pydantic import BaseModel

from app.core.config import settings
from app.services import assistant, speaker

router = APIRouter(prefix="/assistant", tags=["assistant"])


class AssistantStatus(BaseModel):
    enabled: bool


@router.get("/status", response_model=AssistantStatus)
async def status():
    return AssistantStatus(enabled=assistant.enabled())


@router.websocket("/live")
async def live_session(ws: WebSocket, user: str = ""):
    """Voice conversation; see app.services.assistant for the protocol.

    Browsers can't set headers on a WebSocket, so the user comes as ?user=.
    """
    # Accepted first, so the browser sees why it is turned away.
    await ws.accept()
    if user not in (settings.user1_name, settings.user2_name):
        await ws.close(code=4401, reason="Unknown user")
        return
    if not assistant.enabled():
        await ws.close(code=4503, reason="Assistant is not configured")
        return
    await assistant.run(assistant.BrowserChannel(ws), ws.app)
    try:
        await ws.close()
    except RuntimeError:
        pass  # already closed by the browser


@router.get("/speaker/{reply_id}.flac")
async def speaker_reply(reply_id: str):
    """A spoken reply, fetched by the kitchen speaker to play it."""
    flac = speaker.replies.get(reply_id)
    if flac is None:
        raise HTTPException(status_code=404, detail="No such reply")
    return Response(flac, media_type="audio/flac")
