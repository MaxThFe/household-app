"""Experimental voice assistant for the shopping list.

The browser talks to a live speech-to-speech model. It opens a WebSocket to
the backend and streams its microphone as raw 16-bit mono PCM at 24 kHz in
binary frames; the backend relays it to the model, runs the model's changes
through the app's own shopping endpoints, and sends the model's speech back
the same way. Everything else goes as JSON text frames:

  to the browser    {"type": "ready"}                      the model is listening
                    {"type": "speech"}                     the user started talking
                    {"type": "transcript", "text": ...}    what the user said
                    {"type": "reply", "text": ...}         what the model said
                    {"type": "actions", "actions": [...]}  changes to the list
                    {"type": "turn_done"}                  the model has finished its turn
                    {"type": "error", "message": ...}
  from the browser  {"type": "end"}                        hang up

Two providers speak this to the browser: Gemini Live and OpenAI Realtime
(HT_LIVE_PROVIDER). Each is one function below; the browser and the tools
stay the same.
"""

import asyncio
import base64
import json
import logging
from typing import Awaitable, Callable

import httpx
import websockets
from fastapi import WebSocket, WebSocketDisconnect

from app.core.config import settings

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000

INSTRUCTIONS = """\
You run the shared shopping list of a two-person household, by voice, talking
with {user}. Speak English, briefly and warmly, like a helpful housemate.

Change the list with the tools, calling them straight away without saying
anything first; never claim a change you did not make. Name items the way the
list already does: short, with a capital first letter, like "Milk" or "Cherry
tomatoes". Give a quantity only when the user says one, and a unit only for
measures like g, kg or l; plain counts ("a dozen eggs") have no unit. Put food
and drink in "supermarket" and things like cleaning products, toiletries and
kitchen roll in "household", unless the user names a category on the list.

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

_ITEM = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "quantity": {"type": ["number", "null"]},
        "unit": {"type": "string", "description": "e.g. g, kg, l, pack; empty if none"},
        "store": {"type": "string", "description": "supermarket, household or a category on the list"},
    },
    "required": ["name", "quantity", "unit", "store"],
    "additionalProperties": False,
}

TOOLS = [
    {
        "type": "function",
        "name": "add_items",
        "description": "Add one or more items to the shopping list.",
        "parameters": {
            "type": "object",
            "properties": {"items": {"type": "array", "items": _ITEM}},
            "required": ["items"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "update_item",
        "description": "Change an item on the list. Pass null for fields to leave unchanged.",
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "name": {"type": ["string", "null"]},
                "quantity": {"type": ["number", "null"]},
                "unit": {"type": ["string", "null"]},
                "store": {"type": ["string", "null"]},
            },
            "required": ["id", "name", "quantity", "unit", "store"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "remove_items",
        "description": "Remove items from the list by id.",
        "parameters": {
            "type": "object",
            "properties": {"ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
]


def enabled() -> bool:
    key = {"gemini": settings.gemini_api_key, "openai": settings.openai_api_key}.get(settings.live_provider)
    return bool(key)


_llm = None


def _client():
    global _llm
    if _llm is None:
        from openai import AsyncOpenAI

        _llm = AsyncOpenAI(api_key=settings.openai_api_key)
    return _llm


# --- The shopping list -------------------------------------------------------


def _list_for_prompt(shopping: dict) -> str:
    lines = []
    for store, items in shopping["categories"].items():
        for item in items:
            amount = " ".join(
                str(x) for x in (_number(item["quantity"]), item["unit"]) if x not in (None, "")
            )
            lines.append(f"- id {item['id']}: {item['name']}" + (f" ({amount})" if amount else "") + f" [{store}]")
    return "\n".join(lines) or "(the list is empty)"


def _number(q):
    return int(q) if isinstance(q, float) and q.is_integer() else q


def _describe(item: dict) -> str:
    amount = " ".join(str(x) for x in (_number(item.get("quantity")), item.get("unit")) if x not in (None, ""))
    return f"{amount} {item['name']}".strip()


class Toolbox:
    """Runs the model's tool calls against the app's own shopping endpoints."""

    def __init__(self, api: httpx.AsyncClient, names: dict[int, str]):
        self.api = api
        self.names = names
        self.actions: list[str] = []

    async def call(self, name: str, arguments: str) -> tuple[str, list[str]]:
        """Returns the output for the model and the changes made."""
        try:
            output, actions = await self._run(name, json.loads(arguments or "{}"))
        except Exception as e:
            log.exception("assistant tool %s failed", name)
            return json.dumps({"error": str(e)}), []
        log.info("assistant tool %s %s -> %s", name, arguments, output)
        self.actions += actions
        return output, actions

    async def _run(self, name: str, args: dict) -> tuple[str, list[str]]:
        api, names = self.api, self.names
        actions: list[str] = []
        results = []
        if name == "add_items":
            for item in args["items"]:
                body = {k: v for k, v in item.items() if v not in (None, "")}
                body.setdefault("store", "supermarket")
                res = await api.post("/shopping", json=body)
                ok = res.status_code == 201
                results.append({"name": item["name"], "ok": ok, **({"id": res.json()["id"]} if ok else {})})
                if ok:
                    names[res.json()["id"]] = item["name"]
                    actions.append(f"Added {_describe(item)}")
        elif name == "update_item":
            body = {k: v for k, v in args.items() if k != "id" and v is not None}
            res = await api.patch(f"/shopping/{args['id']}", json=body)
            ok = res.status_code == 200
            results.append({"id": args["id"], "ok": ok, **({"item": res.json()} if ok else {"error": res.text})})
            if ok:
                actions.append(f"Changed {names.get(args['id'], 'an item')} to {_describe(res.json())}")
        elif name == "remove_items":
            for item_id in args["ids"]:
                res = await api.delete(f"/shopping/{item_id}")
                ok = res.status_code == 204
                results.append({"id": item_id, "ok": ok})
                if ok:
                    actions.append(f"Removed {names.get(item_id, f'item {item_id}')}")
        else:
            return json.dumps({"error": f"unknown tool {name}"}), []
        return json.dumps(results), actions


# --- The session ---------------------------------------------------------------

Send = Callable[[dict], Awaitable[None]]


async def run(ws: WebSocket, app, user: str) -> None:
    """Runs one conversation until either side hangs up or time runs out."""
    transport = httpx.ASGITransport(app=app)
    # The app calls its own shopping endpoints in-process, as the speaker.
    async with httpx.AsyncClient(
        transport=transport, base_url="http://app/api/v1", headers={"X-User": user}
    ) as api:
        shopping = (await api.get("/shopping")).json()
        names = {i["id"]: i["name"] for items in shopping["categories"].values() for i in items}
        tools = Toolbox(api, names)
        instructions = INSTRUCTIONS.format(user=user, shopping_list=_list_for_prompt(shopping))

        async def send(message: dict) -> None:
            await ws.send_text(json.dumps(message))

        provider = {"gemini": _gemini, "openai": _openai}.get(settings.live_provider)
        if provider is None:
            await send({"type": "error", "message": f"Unknown live provider {settings.live_provider}"})
            return
        try:
            await asyncio.wait_for(provider(ws, send, instructions, tools), settings.live_max_seconds)
        except asyncio.TimeoutError:
            log.info("assistant session for %s hit the %ss limit", user, settings.live_max_seconds)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            log.exception("assistant session failed")
            try:
                await send({"type": "error", "message": f"Assistant failed: {e}"})
            except Exception:
                pass
        log.info("assistant session for %s ended; actions: %s", user, tools.actions)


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


# --- OpenAI Realtime -----------------------------------------------------------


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
                "transcription": {"model": settings.openai_transcription_model, "language": "en"},
                "turn_detection": {"type": "semantic_vad", "eagerness": "high"},
            },
            "output": {"format": pcm, "voice": settings.openai_voice},
        },
        "tools": TOOLS,
    }
    async with _client().realtime.connect(model=settings.openai_live_model, max_retries=0) as conn:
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
                    log.warning("assistant openai error: %s", event.error)
                    await send({"type": "error", "message": event.error.message})

        await _until_first(_from_browser(ws, to_model), from_model())


# --- Gemini Live -----------------------------------------------------------------

GEMINI_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)


async def _gemini(ws: WebSocket, send: Send, instructions: str, tools: Toolbox) -> None:
    setup = {
        "model": f"models/{settings.gemini_live_model}",
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": settings.gemini_voice}}},
        },
        "systemInstruction": {"parts": [{"text": instructions}]},
        "tools": [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"], "parametersJsonSchema": t["parameters"]}
            for t in TOOLS
        ]}],
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }
    headers = {"x-goog-api-key": settings.gemini_api_key}
    async with websockets.connect(GEMINI_URL, additional_headers=headers, max_size=None) as conn:
        await conn.send(json.dumps({"setup": setup}))

        async def to_model(chunk: bytes) -> None:
            audio = {"data": base64.b64encode(chunk).decode(), "mimeType": f"audio/pcm;rate={SAMPLE_RATE}"}
            await conn.send(json.dumps({"realtimeInput": {"audio": audio}}))

        async def from_model() -> None:
            heard, said = "", ""
            answered = False  # the model has spoken since its last tool call

            async def flush_heard() -> None:
                nonlocal heard
                if heard.strip():
                    await send({"type": "transcript", "text": heard.strip()})
                heard = ""

            async for raw in conn:
                message = json.loads(raw)
                if "setupComplete" in message:
                    await send({"type": "ready"})
                elif "toolCall" in message:
                    await flush_heard()
                    responses, changed = [], []
                    for call in message["toolCall"].get("functionCalls", []):
                        output, actions = await tools.call(call["name"], json.dumps(call.get("args", {})))
                        changed += actions
                        responses.append({"id": call.get("id"), "name": call["name"], "response": {"result": output}})
                    await conn.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
                    if changed:
                        await send({"type": "actions", "actions": changed})
                    answered = False
                elif content := message.get("serverContent"):
                    if text := content.get("inputTranscription", {}).get("text"):
                        if not heard:
                            await send({"type": "speech"})
                        heard += text
                    for part in content.get("modelTurn", {}).get("parts", []):
                        if data := part.get("inlineData", {}).get("data"):
                            await flush_heard()
                            answered = True
                            await ws.send_bytes(base64.b64decode(data))
                    if text := content.get("outputTranscription", {}).get("text"):
                        said += text
                    if content.get("turnComplete") and answered:
                        await flush_heard()
                        if said.strip():
                            await send({"type": "reply", "text": said.strip()})
                        said = ""
                        await send({"type": "turn_done"})
                elif "goAway" in message:
                    log.info("gemini is closing the session: %s", message["goAway"])

        await _until_first(_from_browser(ws, to_model), from_model())
