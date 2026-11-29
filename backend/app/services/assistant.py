"""Experimental voice assistant for the shopping list.

Everything runs on OpenAI: speech is transcribed, the transcript goes to a model
that edits the list through the app's own shopping endpoints, and the model's
reply is spoken back.
"""

import json
import logging
from dataclasses import dataclass, field

import httpx

from app.core.config import settings

log = logging.getLogger(__name__)

MAX_TURNS = 5

INSTRUCTIONS = """\
You run the shared shopping list of a two-person household, by voice. The
user's words come from speech recognition, so read past small mistakes.

Change the list with the tools; never claim a change you did not make. Name
items the way the list already does: short, with a capital first letter, like
"Milk" or "Cherry tomatoes". Give a quantity only when the user says one, and
a unit only for measures like g, kg or l; plain counts ("a dozen eggs") have
no unit. Put food and drink in "supermarket" and things like cleaning
products, toiletries and kitchen roll in "household", unless the user names a
category on the list.

To remove or change items, use the ids from the current list. When one item
on the list matches what the user means, act on it; ask only when several
match or none does.

When you are done, answer in one short spoken sentence, with no markdown or
lists, saying what changed ("Added milk and two eggs."), what was already on
the list, or what you need to know.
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
        "strict": True,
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
        "strict": True,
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
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"ids": {"type": "array", "items": {"type": "integer"}}},
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
]


@dataclass
class Result:
    transcript: str
    reply: str
    actions: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.actions)


def enabled() -> bool:
    return bool(settings.openai_api_key)


_llm = None


def _client():
    global _llm
    if _llm is None:
        from openai import AsyncOpenAI

        _llm = AsyncOpenAI(api_key=settings.openai_api_key)
    return _llm


async def transcribe(audio: bytes, filename: str, content_type: str) -> str:
    res = await _client().audio.transcriptions.create(
        model=settings.stt_model, file=(filename, audio, content_type), language="en",
    )
    return res.text.strip()


# Raw 16-bit mono PCM at this rate, so the browser can play it as it arrives.
SPEECH_SAMPLE_RATE = 24000


async def stream_speech(text: str):
    async with _client().audio.speech.with_streaming_response.create(
        model=settings.tts_model,
        voice=settings.tts_voice,
        input=text,
        instructions=settings.tts_instructions,
        response_format="pcm",
    ) as res:
        async for chunk in res.iter_bytes(4800):
            yield chunk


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


async def _run_tool(api: httpx.AsyncClient, name: str, args: dict, names: dict[int, str]) -> tuple[str, list[str]]:
    """Run one tool call against the shopping endpoints; returns output and actions."""
    actions: list[str] = []
    results = []
    if name == "add_items":
        for item in args["items"]:
            body = {k: v for k, v in item.items() if v not in (None, "")}
            body.setdefault("store", "supermarket")
            res = await api.post("/shopping", json=body)
            ok = res.status_code == 201
            results.append({"name": item["name"], "ok": ok})
            if ok:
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


async def respond(app, user: str, transcript: str) -> Result:
    """Let the model act on the shopping list for what the user said."""
    result = Result(transcript=transcript, reply="")
    if not transcript:
        result.reply = "Sorry, I didn't catch that."
        return result

    # The app calls its own shopping endpoints in-process, as the speaker.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://app/api/v1", headers={"X-User": user}
    ) as api:
        shopping = (await api.get("/shopping")).json()
        names = {i["id"]: i["name"] for items in shopping["categories"].values() for i in items}
        conversation: list = [{
            "role": "user",
            "content": f"Current shopping list:\n{_list_for_prompt(shopping)}\n\n{user} says: {transcript}",
        }]

        for _ in range(MAX_TURNS):
            response = await _client().responses.create(
                model=settings.assistant_model,
                instructions=INSTRUCTIONS,
                input=conversation,
                tools=TOOLS,
                reasoning={"effort": "low"},
            )
            conversation += response.output
            calls = [out for out in response.output if out.type == "function_call"]
            if not calls:
                result.reply = response.output_text.strip()
                break
            for call in calls:
                args = json.loads(call.arguments)
                output, actions = await _run_tool(api, call.name, args, names)
                log.info("assistant tool %s %s -> %s", call.name, call.arguments, output)
                result.actions += actions
                conversation.append({"type": "function_call_output", "call_id": call.call_id, "output": output})

    if not result.reply:
        result.reply = ". ".join(result.actions) + "." if result.actions else "Sorry, something went wrong."
    log.info("assistant %s: %r -> %r", user, transcript, result.reply)
    return result
