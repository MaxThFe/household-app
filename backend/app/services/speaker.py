"""The kitchen speaker (an ESPHome ReSpeaker Lite) as a way to talk to Bannister.

The backend keeps a connection to the speaker's native API. When its wake word
fires, the speaker streams its microphone (16 kHz PCM) here and the
conversation runs as on the phone, over a SpeakerChannel. One question, one
answer: as soon as the model starts speaking, the speaker is told to fetch
/api/v1/assistant/speaker/<id>.flac, which streams the reply as FLAC while the
model is still producing it (it speaks at talking speed, so waiting for the
whole reply would add its full length to the wait).
The voice-assistant events sent along the way drive the speaker's LED ring.
"""

import asyncio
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

replies: "OrderedDict[str, Reply]" = OrderedDict()  # id -> reply, the last few


def _resample(pcm: bytes, rate_in: int, rate_out: int) -> np.ndarray:
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if len(x) == 0:
        return x.astype(np.int16)
    n = int(len(x) * rate_out / rate_in)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.int16)


class Reply:
    """The model's speech, encoded as 48 kHz mono FLAC (what the speaker announces in)
    while it comes in, for the speaker to stream."""

    def __init__(self):
        self.flac = bytearray()  # the file so far
        self._pos = 0
        self._last = 0  # the previous sample, to upsample smoothly across chunks
        self._grew = asyncio.Event()
        self.done = False
        self._encoder = sf.SoundFile(self, "w", 48000, 1, format="FLAC", subtype="PCM_16")

    # The file object the encoder writes to. On close it seeks back to fill in the
    # length in the header, which a listener already streaming simply doesn't get.
    def write(self, data) -> int:
        data = bytes(data)
        self.flac[self._pos:self._pos + len(data)] = data
        self._pos += len(data)
        self._grew.set()
        return len(data)

    def seek(self, offset: int, whence: int = 0) -> int:
        self._pos = offset + (0, self._pos, len(self.flac))[whence]
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, n: int = -1) -> bytes:
        return b""

    def add(self, pcm_24k: bytes) -> None:
        x = np.frombuffer(pcm_24k, dtype=np.int16).astype(np.float32)
        if len(x):
            out = np.empty(2 * len(x), dtype=np.float32)  # 24 -> 48 kHz
            out[0::2] = (np.concatenate(([self._last], x[:-1])) + x) / 2
            out[1::2] = x
            self._last = x[-1]
            self._encoder.write(out.astype(np.int16))

    def finish(self) -> None:
        if not self.done:
            self.done = True
            self._encoder.close()
            self._grew.set()

    async def stream(self) -> AsyncIterator[bytes]:
        sent = 0
        while True:
            self._grew.clear()
            if len(self.flac) > sent:
                chunk = bytes(self.flac[sent:])
                sent += len(chunk)
                yield chunk
            elif self.done:
                return
            else:
                await self._grew.wait()


def keep_reply(reply: Reply) -> str:
    reply_id = uuid.uuid4().hex
    replies[reply_id] = reply
    while len(replies) > 5:
        replies.popitem(last=False)
    return reply_id


class SpeakerChannel:
    """One conversation through the speaker, ending after the model's first reply."""

    def __init__(self, client: APIClient):
        self.client = client
        self.mic: asyncio.Queue[bytes | None] = asyncio.Queue()
        self.reply: Reply | None = None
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
            # Told to the speaker only once the model answers (send_audio): the end of
            # speech makes it stop the microphone, which must not end things early.
            self.heard = message["text"]
        elif kind == "turn_done":
            self.end()
        elif kind == "error":
            self.event(Event.VOICE_ASSISTANT_ERROR, {"code": "error", "message": message["message"]})
            self.end()

    async def send_audio(self, chunk: bytes) -> None:
        if self.reply is None:  # the model starts speaking: have the speaker play along
            self.reply = Reply()
            reply_id = keep_reply(self.reply)
            self.event(Event.VOICE_ASSISTANT_STT_VAD_END)
            self.event(Event.VOICE_ASSISTANT_STT_END, {"text": self.heard})
            self.event(Event.VOICE_ASSISTANT_INTENT_START)
            self.event(Event.VOICE_ASSISTANT_INTENT_END)
            self.event(Event.VOICE_ASSISTANT_TTS_START, {"text": ""})
            url = f"{settings.speaker_reply_base_url.rstrip('/')}/api/v1/assistant/speaker/{reply_id}.flac"
            self.event(Event.VOICE_ASSISTANT_TTS_END, {"url": url})
        self.reply.add(chunk)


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
        if channel.reply is not None:
            channel.reply.finish()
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
