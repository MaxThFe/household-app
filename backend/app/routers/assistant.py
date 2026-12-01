from fastapi import APIRouter, WebSocket
from pydantic import BaseModel

from app.core.config import settings
from app.services import assistant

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
    await assistant.run(ws, ws.app, user)
    try:
        await ws.close()
    except RuntimeError:
        pass  # already closed by the browser
