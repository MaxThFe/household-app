"""Experimental voice assistant: Bannister, for the household.

A live speech-to-speech model hears the user and acts through tools. The tools
come from MCP servers (the shopping list and the lights, mcp_*.py); at
the start of each conversation the assistant connects to every server, offers
the model all their tools, and puts each server's instructions in the prompt.

A conversation runs over a Channel: the phone (a WebSocket from the browser,
below) or the kitchen speaker (speaker.py). Audio is raw 16-bit mono PCM at
24 kHz both ways. The phone's protocol: binary frames carry audio, everything
else goes as JSON text frames:

  to the browser    {"type": "ready"}                      the model is listening
                    {"type": "speech"}                     the user started talking
                    {"type": "transcript", "text": ...}    what the user said
                    {"type": "reply", "text": ...}         what the model said
                    {"type": "actions", "actions": [...]}  changes made
                    {"type": "turn_done"}                  the model has finished its turn
                    {"type": "error", "message": ...}
  from the browser  {"type": "end"}                        hang up

Two providers speak this: Gemini Live and OpenAI Realtime (HT_LIVE_PROVIDER).
Each is one function below; the channels and the tools stay the same.
"""

import asyncio
import base64
import json
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from typing import AsyncIterator, Protocol

import httpx
import websockets
from fastapi import WebSocket, WebSocketDisconnect
from mcp import Client

from app.core.config import settings
from app.services.mcp_lights import lights_server
from app.services.mcp_shopping import shopping_server

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000

INSTRUCTIONS = """\
You are Bannister, the butler of a two-person household. Speak English
with a refined British accent, as a courteous, unflappable British butler
with a touch of dry wit, and keep it brief.

Act with your tools, calling them straight away without saying anything first;
never claim a change you did not make. When asked for something none of your
tools can do, say in one short sentence that you can't do that yet. Don't ask
questions back unless what the user said makes no sense at all.

After acting, confirm in one short sentence what changed ("Added milk and two
eggs."), what was already done, or what you could not do. Don't offer further
help and don't ask whether there is anything else.

What you can work with:

{sections}
"""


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


# --- Tools, from MCP servers ------------------------------------------------------


def _inline_refs(schema: dict) -> dict:
    """Resolves $ref/$defs, which the live models don't all accept."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items() if k not in ("$defs", "title")}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


class Tools:
    """The tools of all connected MCP servers, as one set for the model."""

    def __init__(self):
        self.tools: list[dict] = []  # {"type": "function", "name", "description", "parameters"}
        self.sections: list[str] = []  # each server's instructions
        self.actions: list[str] = []  # everything changed in this conversation
        self._owner: dict[str, Client] = {}

    async def add(self, name: str, client: Client) -> None:
        if client.instructions:
            self.sections.append(f"## {name}\n{client.instructions.strip()}")
        for tool in (await client.list_tools()).tools:
            if tool.name in self._owner:
                log.warning("assistant: tool %s from %s hides one of the same name", tool.name, name)
            self._owner[tool.name] = client
            self.tools = [t for t in self.tools if t["name"] != tool.name]
            self.tools.append({"type": "function", "name": tool.name, "description": tool.description or "",
                               "parameters": _inline_refs(tool.input_schema)})

    async def call(self, name: str, arguments: str) -> tuple[str, list[str]]:
        """Returns the output for the model and the changes made."""
        client = self._owner.get(name)
        if client is None:
            return json.dumps({"error": f"unknown tool {name}"}), []
        try:
            result = await client.call_tool(name, json.loads(arguments or "{}"))
        except Exception as e:
            log.exception("assistant tool %s failed", name)
            return json.dumps({"error": str(e)}), []
        output = "\n".join(c.text for c in result.content if getattr(c, "text", None))
        log.info("assistant tool %s %s -> %s", name, arguments, output)
        actions = []
        if not result.is_error:
            try:
                actions = list(json.loads(output).get("actions", []))
            except (ValueError, AttributeError):
                pass
        self.actions += actions
        return output, actions


@asynccontextmanager
async def connect_tools(api: httpx.AsyncClient) -> AsyncIterator[Tools]:
    """Connects to every MCP server for one conversation."""
    servers = {"Shopping list": await shopping_server(api), "Lights": await lights_server(api)}
    tools = Tools()
    async with AsyncExitStack() as stack:
        for name, server in servers.items():
            if server is not None:  # e.g. no lights set up
                await tools.add(name, await stack.enter_async_context(Client(server)))
        yield tools


# --- The session ---------------------------------------------------------------


class Channel(Protocol):
    def audio(self) -> AsyncIterator[bytes]:
        """The user's audio, 24 kHz PCM; ends when the conversation should end."""

    async def send(self, message: dict) -> None:
        """An event, as in the protocol at the top."""

    async def send_audio(self, chunk: bytes) -> None:
        """The model's speech, 24 kHz PCM."""


class BrowserChannel:
    def __init__(self, ws: WebSocket):
        self.ws = ws

    async def audio(self) -> AsyncIterator[bytes]:
        while True:
            message = await self.ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("bytes"):
                yield message["bytes"]
            elif message.get("text") and json.loads(message["text"]).get("type") == "end":
                return

    async def send(self, message: dict) -> None:
        await self.ws.send_text(json.dumps(message))

    async def send_audio(self, chunk: bytes) -> None:
        await self.ws.send_bytes(chunk)


async def run(channel: Channel, app) -> None:
    """Runs one conversation until the channel ends it or time runs out."""
    transport = httpx.ASGITransport(app=app)
    # The app calls its own endpoints in-process. They only check that a
    # household member is named; nothing records who it was.
    async with httpx.AsyncClient(
        transport=transport, base_url="http://app/api/v1", headers={"X-User": settings.user1_name}
    ) as api, connect_tools(api) as tools:
        instructions = INSTRUCTIONS.format(sections="\n\n".join(tools.sections))
        provider = {"gemini": _gemini, "openai": _openai}.get(settings.live_provider)
        if provider is None:
            await channel.send({"type": "error", "message": f"Unknown live provider {settings.live_provider}"})
            return
        try:
            await asyncio.wait_for(provider(channel, instructions, tools), settings.live_max_seconds)
        except asyncio.TimeoutError:
            log.info("assistant session hit the %ss limit", settings.live_max_seconds)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            log.exception("assistant session failed")
            try:
                await channel.send({"type": "error", "message": f"Assistant failed: {e}"})
            except Exception:
                pass
        log.info("assistant session ended; actions: %s", tools.actions)


async def _from_user(channel: Channel, on_audio) -> None:
    """Forwards the user's audio until the channel ends."""
    async for chunk in channel.audio():
        await on_audio(chunk)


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


async def _openai(channel: Channel, instructions: str, tools: Tools) -> None:
    send = channel.send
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
        "tools": tools.tools,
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
                    await channel.send_audio(base64.b64decode(event.delta))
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

        await _until_first(_from_user(channel, to_model), from_model())


# --- Gemini Live -----------------------------------------------------------------

GEMINI_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)


async def _gemini(channel: Channel, instructions: str, tools: Tools) -> None:
    send = channel.send
    setup = {
        "model": f"models/{settings.gemini_live_model}",
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": settings.gemini_voice}}},
        },
        "systemInstruction": {"parts": [{"text": instructions}]},
        "tools": [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"], "parametersJsonSchema": t["parameters"]}
            for t in tools.tools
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
                            await channel.send_audio(base64.b64decode(data))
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

        await _until_first(_from_user(channel, to_model), from_model())
