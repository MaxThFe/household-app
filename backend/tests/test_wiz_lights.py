"""Tests for the WiZ bulbs. Pilot payloads are trimmed from real bulbs on the LAN."""

import asyncio
import json

from app.services import wiz_lights
from app.services.wiz_lights import WizError

ON = {"state": True, "temp": 2700, "dimming": 60}
OFF = {"state": False, "temp": 2700, "dimming": 20}


def test_room_state_counts_on_and_unreachable_bulbs(monkeypatch):
    monkeypatch.setattr(wiz_lights, "light_rooms", lambda: {"Living room": {"Window": "a", "Book shelf": "b", "Lamp": "c"}})
    monkeypatch.setattr(wiz_lights, "_bulbs", {"a": ON, "b": OFF, "c": None})
    assert wiz_lights.get_lights() == [
        {
            "room": "Living room", "lights": 3, "reachable": 2, "on": 1, "brightness": 60,
            "bulbs": [
                {"name": "Window", "reachable": True, "on": True, "brightness": 60},
                {"name": "Book shelf", "reachable": True, "on": False, "brightness": 20},
                {"name": "Lamp", "reachable": False, "on": False, "brightness": None},
            ],
        }
    ]


def test_brightness_turns_the_room_on_despite_a_quiet_bulb(monkeypatch):
    calls = []

    async def fake_call(host, method, params=None):
        calls.append((host, params))
        if host == "b":
            raise WizError("no answer")
        return {"success": True}

    monkeypatch.setattr(wiz_lights, "light_rooms", lambda: {"Living room": {"Window": "a", "Book shelf": "b"}})
    monkeypatch.setattr(wiz_lights, "_bulbs", {"a": OFF, "b": OFF})
    monkeypatch.setattr(wiz_lights, "_call", fake_call)
    asyncio.run(wiz_lights.set_room("Living room", brightness=70))

    assert calls == [("a", {"state": True, "dimming": 70}), ("b", {"state": True, "dimming": 70})]
    assert wiz_lights._bulbs["a"]["dimming"] == 70
    assert wiz_lights._bulbs["b"] is None


class DroppyBulb(asyncio.DatagramProtocol):
    """A bulb on a local UDP socket that loses the first packet it gets."""

    received = 0

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        self.received += 1
        if self.received > 1:
            self.transport.sendto(json.dumps({"result": ON}).encode(), addr)


def test_call_resends_a_lost_packet(monkeypatch):
    monkeypatch.setattr(wiz_lights, "_ATTEMPT_TIMEOUT_SECONDS", 0.1)

    async def run():
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            DroppyBulb, local_addr=("127.0.0.1", 0)
        )
        monkeypatch.setattr(wiz_lights, "PORT", transport.get_extra_info("sockname")[1])
        try:
            return await wiz_lights._call("127.0.0.1", "getPilot")
        finally:
            transport.close()

    assert asyncio.run(run()) == ON
