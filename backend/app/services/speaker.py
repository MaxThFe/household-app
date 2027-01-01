"""The kitchen speaker (an ESPHome ReSpeaker Lite) as a way to talk to Bannister.

The backend keeps a connection to the speaker's native API. When its wake word
fires, the speaker streams its microphone (16 kHz PCM) here and the
conversation runs as on the phone, over a SpeakerChannel. One question, one
answer: once the model has replied, the reply is encoded as FLAC and the
speaker is told to fetch and play it from /api/v1/assistant/speaker/<id>.flac.
The voice-assistant events sent along the way drive the speaker's LED ring.
"""

import asyncio
import io
import logging
import uuid
from collections import OrderedDict
from typing import AsyncIterator

import numpy as np
import soundfile as sf
from aioesphomeapi import APIClient, VoiceAssistantEventType as Event

from app.core.config import settings
from app.services import assistant

log = logging.getLogger(__name__)

MIC_RATE = 16000
NO_SPEECH_S = 8  # give up if nobody talks this long after the wake word

replies: "OrderedDict[str, bytes]" = OrderedDict()  # id -> FLAC, the last few


def _resample(pcm: bytes, rate_in: int, rate_out: int) -> np.ndarray:
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if len(x) == 0:
        return x.astype(np.int16)
    n = int(len(x) * rate_out / rate_in)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.int16)


def to_flac(pcm_24k: bytes) -> bytes:
    """The model's speech as 48 kHz mono FLAC, the format the speaker announces in."""
    out = io.BytesIO()
    sf.write(out, _resample(pcm_24k, assistant.SAMPLE_RATE, 48000), 48000, format="FLAC")
    return out.getvalue()


def keep_reply(flac: bytes) -> str:
    reply_id = uuid.uuid4().hex
    replies[reply_id] = flac
    while len(replies) > 5:
        replies.popitem(last=False)
    return reply_id


class SpeakerChannel:
    """One conversation through the speaker, ending after the model's first reply."""

    def __init__(self, client: APIClient):
        self.client = client
        self.mic: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.reply = bytearray()
        self.said = ""
        self.heard_speech = asyncio.Event()
        self.heard = ""
        self.mic_stopped = False

    def event(self, kind: Event, data: dict | None = None) -> None:
        try:
            self.client.send_voice_assistant_event(kind, data or {})
        except Exception:
            pass  # the connection dropped; the conversation is ending anyway

    def end(self) -> None:
        self.mic.put_nowait(None)

    async def audio(self) -> AsyncIterator[bytes]:
        silence = bytes(2 * assistant.SAMPLE_RATE // 10)  # 100 ms
        while True:
            try:
                chunk = await asyncio.wait_for(self.mic.get(), 0.1)
            except asyncio.TimeoutError:
                if self.mic_stopped:
                    yield silence  # so the model still hears that the user is done
                continue
            if chunk is None:
                return
            yield _resample(chunk, MIC_RATE, assistant.SAMPLE_RATE).tobytes()

    async def send(self, message: dict) -> None:
        kind = message["type"]
        if kind == "speech":
            self.heard_speech.set()
            self.event(Event.VOICE_ASSISTANT_STT_VAD_START)
        elif kind == "transcript":
            # Told to the speaker only with the reply (in converse): the end of
            # speech makes it stop the microphone, which must not end things early.
            self.heard = message["text"]
        elif kind == "reply":
            self.said = message["text"]
        elif kind == "turn_done":
            self.end()
        elif kind == "error":
            self.event(Event.VOICE_ASSISTANT_ERROR, {"code": "error", "message": message["message"]})
            self.end()

    async def send_audio(self, chunk: bytes) -> None:
        self.reply += chunk


async def converse(client: APIClient, channel: SpeakerChannel, app) -> None:
    """Runs one conversation and plays the reply."""
    channel.event(Event.VOICE_ASSISTANT_RUN_START)
    channel.event(Event.VOICE_ASSISTANT_STT_START)

    async def give_up_if_silent():
        try:
            await asyncio.wait_for(channel.heard_speech.wait(), NO_SPEECH_S)
        except asyncio.TimeoutError:
            log.info("speaker: nobody spoke after the wake word")
            channel.end()

    watchdog = asyncio.create_task(give_up_if_silent())
    try:
        await assistant.run(channel, app)
    finally:
        watchdog.cancel()
    if channel.reply:
        reply_id = keep_reply(to_flac(bytes(channel.reply)))
        channel.event(Event.VOICE_ASSISTANT_STT_VAD_END)
        channel.event(Event.VOICE_ASSISTANT_STT_END, {"text": channel.heard})
        channel.event(Event.VOICE_ASSISTANT_INTENT_START)
        channel.event(Event.VOICE_ASSISTANT_INTENT_END)
        channel.event(Event.VOICE_ASSISTANT_TTS_START, {"text": channel.said})
        url = f"{settings.speaker_reply_base_url.rstrip('/')}/api/v1/assistant/speaker/{reply_id}.flac"
        channel.event(Event.VOICE_ASSISTANT_TTS_END, {"url": url})
    channel.event(Event.VOICE_ASSISTANT_RUN_END)


async def run_speaker_loop(app) -> None:
    """Stays connected to the speaker, reconnecting when it drops."""
    if not (settings.speaker_host and assistant.enabled()):
        return
    while True:
        client = APIClient(settings.speaker_host, 6053, None, client_info="ourhome")
        lost = asyncio.Event()
        current: SpeakerChannel | None = None

        async def on_stop(expected: bool) -> None:
            lost.set()
            if current is not None:
                current.end()  # don't keep a model session open for nobody

        try:
            await client.connect(on_stop=on_stop, login=True)
            log.info("speaker: connected to %s", settings.speaker_host)

            async def on_start(conversation_id, flags, audio_settings, wake_word) -> int | None:
                nonlocal current
                if current is not None:
                    return None  # already in a conversation
                current = SpeakerChannel(client)

                async def go(channel=current):
                    nonlocal current
                    try:
                        await converse(client, channel, app)
                    except Exception:
                        log.exception("speaker conversation failed")
                    finally:
                        current = None

                asyncio.create_task(go())
                return 0  # 0 = send the audio over this API connection

            async def on_stop_run(aborted: bool) -> None:
                if current is None:
                    return
                if aborted:
                    current.end()  # cancelled on the speaker: stop right away
                else:
                    current.mic_stopped = True  # done talking: carry on until the reply

            async def on_audio(data: bytes, *_) -> None:
                if current is not None:
                    current.mic.put_nowait(data)

            client.subscribe_voice_assistant(handle_start=on_start, handle_stop=on_stop_run, handle_audio=on_audio)
            await lost.wait()
            log.info("speaker: connection lost")
        except asyncio.CancelledError:
            await client.disconnect()
            raise
        except Exception as e:
            log.info("speaker: cannot reach %s (%s)", settings.speaker_host, e)
        await asyncio.sleep(10)
