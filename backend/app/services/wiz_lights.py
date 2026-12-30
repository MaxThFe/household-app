"""WiZ Wi-Fi bulbs, controlled over their local UDP API on port 38899.

Each bulb takes JSON commands on the LAN directly, so no WiZ account is
involved. Bulbs are listed by IP per room in .env; one switched off at the wall
simply does not answer and counts as unreachable. A room is switched as a
whole, or one named bulb at a time. UDP can drop a packet, so a
command is resent a few times before a bulb is given up on.

The bulbs do not announce changes made from the WiZ app or a wall switch, so a
short poll keeps their state in memory for the app to read; a change made from
here updates it straight away.
"""

import asyncio
import json
import logging

from app.core.config import settings

logger = logging.getLogger(__name__)

PORT = 38899
POLL_INTERVAL_SECONDS = 15
# A bulb on the LAN answers in tens of milliseconds; resend a few times in case
# a packet was lost before writing it off.
_ATTEMPTS = 3
_ATTEMPT_TIMEOUT_SECONDS = 0.7

# The bulbs' own dimming range; they refuse anything below 10.
MIN_BRIGHTNESS = 10
MAX_BRIGHTNESS = 100


class WizError(Exception):
    """A bulb did not answer, or refused the command."""


def light_rooms() -> dict[str, dict[str, str]]:
    """Room name -> {bulb name: IP}, in display order; rooms without bulbs left out.

    Each bulb is "Name=IP", or a bare IP, which is then named after its place.
    """
    pairs = (
        (settings.wiz_living_room_hosts, "Living room"),
        (settings.wiz_bedroom_hosts, "Bedroom"),
        (settings.wiz_kitchen_hosts, "Kitchen"),
    )
    rooms = {}
    for raw, room in pairs:
        bulbs = {}
        for i, entry in enumerate(e.strip() for e in raw.split(",") if e.strip()):
            name, _, host = entry.rpartition("=")
            bulbs[name.strip() or f"Light {i + 1}"] = host.strip()
        if bulbs:
            rooms[room] = bulbs
    return rooms


# Bulb IP -> its latest getPilot result, or None while it does not answer.
_bulbs: dict[str, dict | None] = {}


class _Reply(asyncio.DatagramProtocol):
    def __init__(self):
        self.answer: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data, addr):
        if not self.answer.done():
            self.answer.set_result(data)

    def error_received(self, exc):
        if not self.answer.done():
            self.answer.set_exception(exc)


async def _call(host: str, method: str, params: dict | None = None) -> dict:
    loop = asyncio.get_running_loop()
    message = json.dumps({"method": method, "params": params or {}}).encode()
    try:
        transport, reply = await loop.create_datagram_endpoint(_Reply, remote_addr=(host, PORT))
    except OSError as e:
        raise WizError(f"{host}: {e}") from e
    try:
        for _ in range(_ATTEMPTS):
            transport.sendto(message)
            try:
                data = await asyncio.wait_for(asyncio.shield(reply.answer), _ATTEMPT_TIMEOUT_SECONDS)
                break
            except TimeoutError:
                continue
        else:
            raise WizError(f"{host}: no answer to {method}")
    except OSError as e:
        raise WizError(f"{host}: {e}") from e
    finally:
        transport.close()

    body = json.loads(data)
    if "error" in body:
        raise WizError(f"{host}: {method} refused ({body['error'].get('message')})")
    return body.get("result") or {}


def _bulb_state(name: str, host: str) -> dict:
    pilot = _bulbs.get(host)
    return {
        "name": name,
        "reachable": pilot is not None,
        "on": bool(pilot and pilot.get("state")),
        "brightness": pilot.get("dimming") if pilot else None,
    }


def _room_state(room: str, bulbs: dict[str, str]) -> dict:
    hosts = list(bulbs.values())
    pilots = [_bulbs.get(host) for host in hosts]
    reachable = [p for p in pilots if p is not None]
    on = [p for p in reachable if p.get("state")]
    # Off bulbs keep their dimming, so an off room still shows the brightness
    # it would come back on at.
    dimmed = [p["dimming"] for p in (on or reachable) if p.get("dimming") is not None]
    return {
        "room": room,
        "lights": len(hosts),
        "reachable": len(reachable),
        "on": len(on),
        "brightness": round(sum(dimmed) / len(dimmed)) if dimmed else None,
        "bulbs": [_bulb_state(name, host) for name, host in bulbs.items()],
    }


def get_lights() -> list[dict]:
    """Latest known state per configured room, in display order."""
    return [_room_state(room, bulbs) for room, bulbs in light_rooms().items()]


async def _poll_bulb(host: str) -> None:
    try:
        _bulbs[host] = await _call(host, "getPilot")
    except WizError as e:
        if _bulbs.get(host) is not None:
            logger.info("WiZ bulb went quiet: %s", e)
        _bulbs[host] = None


async def _poll() -> None:
    hosts = [host for bulbs in light_rooms().values() for host in bulbs.values()]
    await asyncio.gather(*(_poll_bulb(host) for host in hosts))


async def run_wiz_poll_loop() -> None:
    if not light_rooms():
        logger.info("No WiZ bulbs configured; light control off")
        return
    while True:
        try:
            await _poll()
        except Exception:
            logger.exception("WiZ poll crashed")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


async def set_room(
    room: str, on: bool | None = None, brightness: int | None = None, bulb: str | None = None
) -> None:
    """Switch every bulb in a room (or just the named one), and/or set its
    brightness, which also turns it on."""
    bulbs = light_rooms().get(room)
    if not bulbs or (bulb is not None and bulb not in bulbs):
        raise KeyError(bulb or room)
    hosts = [bulbs[bulb]] if bulb is not None else list(bulbs.values())

    params: dict = {}
    if brightness is not None:
        params["state"] = True
        params["dimming"] = brightness
    if on is not None:
        params["state"] = on
    if not params:
        return

    # Bulbs that were quiet at the last poll are tried too: they may be back.
    results = await asyncio.gather(
        *(_call(host, "setPilot", params) for host in hosts), return_exceptions=True
    )
    answered = 0
    for host, result in zip(hosts, results):
        if isinstance(result, WizError):
            logger.warning("Could not set a %s light: %s", room, result)
            _bulbs[host] = None
        elif isinstance(result, BaseException):
            raise result
        else:
            answered += 1
            _bulbs[host] = {**(_bulbs.get(host) or {}), **params}
    if not answered:
        raise WizError(f"No light in {room} answered")
    logger.info("Lights %s set to %s", room, params)
