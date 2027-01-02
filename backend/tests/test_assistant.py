"""Tests for the voice assistant: tools from MCP servers, and the speaker's turn."""

import io
import json

import httpx
import pytest
import soundfile as sf
from aioesphomeapi import VoiceAssistantEventType as Event

from app.services import assistant, speaker


def _fake_api(posted=None):
    async def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/lights":
            return httpx.Response(200, json=[{"room": "Living room", "bulbs": [
                {"name": "Window", "reachable": True, "on": False, "brightness": 40}]}])
        if req.method == "PUT":
            return httpx.Response(204)
        if req.method == "GET":
            return httpx.Response(200, json={"categories": {"supermarket": [
                {"id": 1, "name": "Milk", "quantity": 2.0, "unit": "l"}]}})
        if req.method == "POST":
            if posted is not None:
                posted.append(json.loads(req.content))
            return httpx.Response(201, json={"id": 7, **json.loads(req.content)})
        return httpx.Response(204)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://app")


@pytest.mark.asyncio
async def test_the_model_gets_one_flat_list_of_tools_and_their_changes():
    posted = []
    async with _fake_api(posted) as api, assistant.connect_tools(api) as tools:
        assert {t["name"] for t in tools.tools} == {"add_items", "update_item", "remove_items", "set_lights"}
        assert "$ref" not in json.dumps(tools.tools)  # inlined for the live models
        assert "id 1: Milk (2 l)" in tools.sections[0]

        _, actions = await tools.call("add_items", json.dumps({"items": [{"name": "Eggs", "quantity": 6}]}))
        assert actions == ["Added 6 Eggs"]
        assert posted[0]["by_assistant"] is True  # shown as "added by Bannister"
        _, actions = await tools.call("remove_items", json.dumps({"ids": [1]}))
        assert actions == ["Removed Milk"]
        _, actions = await tools.call("set_lights", json.dumps({"room": "Living room", "brightness": 30}))
        assert actions == ["Turned the Living room lights to 30%"]
        output, actions = await tools.call("fly_to_mars", "{}")
        assert actions == [] and "unknown tool" in output


class FakeSpeaker:
    def __init__(self):
        self.events = []

    def send_voice_assistant_event(self, kind, data):
        self.events.append((kind, data))


@pytest.mark.asyncio
async def test_the_speaker_plays_the_reply_once_the_model_is_done(monkeypatch):
    async def fake_run(channel, app):
        channel.mic.put_nowait(b"\x00\x01" * 160)
        async for chunk in channel.audio():
            assert len(chunk) == 2 * 240  # 16 kHz mic, resampled to 24 kHz
            await channel.send({"type": "speech"})
            await channel.send({"type": "transcript", "text": "add milk"})
            await channel.send_audio(b"\x10\x00" * 2400)
            await channel.send({"type": "reply", "text": "Added milk."})
            await channel.send({"type": "turn_done"})

    monkeypatch.setattr(assistant, "run", fake_run)
    monkeypatch.setattr(speaker.settings, "speaker_reply_base_url", "http://gaia:8080/")
    client = FakeSpeaker()
    await speaker.converse(client, speaker.SpeakerChannel(client), app=None)

    kinds = [k for k, _ in client.events]
    assert kinds[:2] == [Event.VOICE_ASSISTANT_RUN_START, Event.VOICE_ASSISTANT_STT_START]
    assert kinds[-1] == Event.VOICE_ASSISTANT_RUN_END
    data = dict(client.events)
    assert data[Event.VOICE_ASSISTANT_STT_END] == {"text": "add milk"}
    url = data[Event.VOICE_ASSISTANT_TTS_END]["url"]
    assert url.startswith("http://gaia:8080/api/v1/assistant/speaker/")
    reply = speaker.replies[url.split("/")[-1].removesuffix(".flac")]
    streamed = b"".join([chunk async for chunk in reply.stream()])
    assert len(streamed) == len(reply.flac)  # only the header's length field differs
    audio, rate = sf.read(io.BytesIO(bytes(reply.flac)))
    assert rate == 48000 and len(audio) == 4800  # 0.1 s of speech


@pytest.mark.asyncio
async def test_the_speaker_gives_up_when_nobody_talks(monkeypatch):
    async def fake_run(channel, app):
        async for _ in channel.audio():
            pass

    monkeypatch.setattr(assistant, "run", fake_run)
    monkeypatch.setattr(speaker, "NO_SPEECH_S", 0.05)
    client = FakeSpeaker()
    await speaker.converse(client, speaker.SpeakerChannel(client), app=None)
    assert [k for k, _ in client.events][-1] == Event.VOICE_ASSISTANT_RUN_END
    assert Event.VOICE_ASSISTANT_TTS_END not in dict(client.events)
