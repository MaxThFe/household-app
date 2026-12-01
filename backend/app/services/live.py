"""Live voice assistant: the browser talks to a speech-to-speech model.

The browser opens a WebSocket to the backend and streams its microphone as
raw 16-bit mono PCM at 24 kHz in binary frames; the backend relays it to the
model and sends the model's speech back the same way. Everything else goes as
JSON text frames:

  to the browser    {"type": "ready"}                      the model is listening
                    {"type": "speech"}                     the user started talking
                    {"type": "transcript", "text": ...}    what the user said
                    {"type": "reply", "text": ...}         what the model said
                    {"type": "actions", "actions": [...]}  changes to the list
                    {"type": "turn_done"}                  the model has finished its turn
                    {"type": "error", "message": ...}
  from the browser  {"type": "end"}                        hang up

The provider sits behind run(), so another live API (Gemini Live) only needs a
function of its own; the browser and the tools stay the same.
"""

import asyncio
import base64
import json
import logging
from typing import Awaitable, Callable

import httpx
from fastapi import WebSocket, WebSocketDisconnect

from app.core.config import settings
from app.services import assistant

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000

INSTRUCTIONS = """\
You run the shared shopping list of a two-person household, by voice, talking
with {user}. Speak English, briefly and warmly, like a helpful housemate.

Change the list with the tools, calling them straight away without saying
anything first; never claim a change you did not make. Name
items the way the list already does: short, with a capital first letter, like
"Milk" or "Cherry tomatoes". Give a quantity only when the user says one, and
a unit only for measures like g, kg or l; plain counts ("a dozen eggs") have
no unit. Put food and drink in "supermarket" and things like cleaning
products, toiletries and kitchen roll in "household", unless the user names a
category on the list.

To remove or change items, use the ids from the list below or from the
results of your own tool calls. When several items could match, act on the
most likely one; when nothing on the list matches, change nothing and say so.
Don't ask questions back unless what the user said makes no sense at all.

After acting, confirm in one short sentence what changed ("Added milk and two
eggs."), what was already on the list, or what you could not do. Don't offer
further help and don't ask whether there is anything else.

The shopping list right now:
{shopping_list}
"""


def enabled() -> bool:
    return assistant.enabled() and settings.assistant_mode == "live"


class Toolbox:
    """Runs the model's tool calls against the app's own shopping endpoints."""

    def __init__(self, api: httpx.AsyncClient, names: dict[int, str]):
        self.api = api
        self.names = names
        self.actions: list[str] = []

    async def call(self, name: str, arguments: str) -> tuple[str, list[str]]:
        try:
            args = json.loads(arguments or "{}")
            output, actions = await assistant._run_tool(self.api, name, args, self.names)
        except Exception as e:
            log.exception("live tool %s failed", name)
            return json.dumps({"error": str(e)}), []
        log.info("live tool %s %s -> %s", name, arguments, output)
        self.actions += actions
        return output, actions


Send = Callable[[dict], Awaitable[None]]


async def run(ws: WebSocket, app, user: str) -> None:
    """Runs one live conversation until either side hangs up or time runs out."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://app/api/v1", headers={"X-User": user}
    ) as api:
        shopping = (await api.get("/shopping")).json()
        names = {i["id"]: i["name"] for items in shopping["categories"].values() for i in items}
        tools = Toolbox(api, names)
        instructions = INSTRUCTIONS.format(user=user, shopping_list=assistant._list_for_prompt(shopping))

        async def send(message: dict) -> None:
            await ws.send_text(json.dumps(message))

        provider = {"openai": _openai}.get(settings.live_provider)
        if provider is None:
            await send({"type": "error", "message": f"Unknown live provider {settings.live_provider}"})
            return
        try:
            await asyncio.wait_for(provider(ws, send, instructions, tools), settings.live_max_seconds)
        except asyncio.TimeoutError:
            log.info("live session for %s hit the %ss limit", user, settings.live_max_seconds)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            log.exception("live session failed")
            try:
                await send({"type": "error", "message": f"Assistant failed: {e}"})
            except Exception:
                pass
        log.info("live session for %s ended; actions: %s", user, tools.actions)


async def _from_browser(ws: WebSocket, on_audio: Callable[[bytes], Awaitable[None]]) -> None:
    """Forwards the browser's audio until it hangs up."""
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        if message.get("bytes"):
            await on_audio(message["bytes"])
        elif message.get("text"):
            if json.loads(message["text"]).get("type") == "end":
                return


async def _until_first(*coroutines) -> None:
    """Runs the coroutines until one finishes, then cancels the rest."""
    tasks = [asyncio.create_task(c) for c in coroutines]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()  # re-raises a failure
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


# --- OpenAI Realtime -------------------------------------------------------


def _openai_tools() -> list[dict]:
    return [
        {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in assistant.TOOLS
    ]


async def _openai(ws: WebSocket, send: Send, instructions: str, tools: Toolbox) -> None:
    pcm = {"type": "audio/pcm", "rate": SAMPLE_RATE}
    session = {
        "type": "realtime",
        "instructions": instructions,
        "output_modalities": ["audio"],
        "audio": {
            "input": {
                "format": pcm,
                "noise_reduction": {"type": "near_field"},
                "transcription": {"model": settings.stt_model, "language": "en"},
                "turn_detection": {"type": "semantic_vad", "eagerness": "high"},
            },
            "output": {"format": pcm, "voice": settings.live_voice},
        },
        "tools": _openai_tools(),
    }
    async with assistant._client().realtime.connect(model=settings.live_model, max_retries=0) as conn:
        await conn.session.update(session=session)

        async def to_model(chunk: bytes) -> None:
            await conn.input_audio_buffer.append(audio=base64.b64encode(chunk).decode())

        async def from_model() -> None:
            async for event in conn:
                kind = event.type
                if kind == "session.updated":
                    await send({"type": "ready"})
                elif kind == "input_audio_buffer.speech_started":
                    await send({"type": "speech"})
                elif kind == "conversation.item.input_audio_transcription.completed":
                    await send({"type": "transcript", "text": event.transcript.strip()})
                elif kind == "response.output_audio.delta":
                    await ws.send_bytes(base64.b64decode(event.delta))
                elif kind == "response.output_audio_transcript.done":
                    await send({"type": "reply", "text": event.transcript.strip()})
                elif kind == "response.done":
                    calls = [item for item in (event.response.output or []) if item.type == "function_call"]
                    if not calls:
                        await send({"type": "turn_done"})
                        continue
                    changed: list[str] = []
                    for call in calls:
                        output, actions = await tools.call(call.name, call.arguments)
                        changed += actions
                        await conn.conversation.item.create(
                            item={"type": "function_call_output", "call_id": call.call_id, "output": output}
                        )
                    if changed:
                        await send({"type": "actions", "actions": changed})
                    await conn.response.create()  # let the model say what it did
                elif kind == "error":
                    log.warning("live openai error: %s", event.error)
                    await send({"type": "error", "message": event.error.message})

        await _until_first(_from_browser(ws, to_model), from_model())
