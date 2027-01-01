"""The WiZ lights as an MCP server, for the voice assistant.

Like mcp_shopping: built per conversation, with the lights as they are now in
its instructions, and one tool that goes through the app's own endpoints.
"""

import httpx
from mcp.server.mcpserver import MCPServer
from pydantic import Field

from app.services.wiz_lights import MAX_BRIGHTNESS, MIN_BRIGHTNESS

INSTRUCTIONS = """\
The lights, by room. A brightness also turns a light on. "Dim" means about
30%, "bright" or "full" 100%. Without a bulb, the whole room changes.

The lights right now:
{lights}
"""


def _describe(rooms: list[dict]) -> str:
    lines = []
    for room in rooms:
        bulbs = ", ".join(
            f"{b['name']} ({'on' if b['on'] else 'off'}" + (f" {b['brightness']}%" if b["on"] and b["brightness"] else "")
            + ("" if b["reachable"] else ", not answering") + ")"
            for b in room["bulbs"]
        )
        lines.append(f"- {room['room']}: {bulbs}")
    return "\n".join(lines) or "(no lights set up)"


async def lights_server(api: httpx.AsyncClient) -> MCPServer | None:
    rooms = (await api.get("/lights")).json()
    if not rooms:
        return None
    server = MCPServer("lights", instructions=INSTRUCTIONS.format(lights=_describe(rooms)))

    @server.tool(description="Switch the lights of a room, or one bulb in it, on or off, or set their brightness.")
    async def set_lights(
        room: str,
        bulb: str | None = None,
        on: bool | None = None,
        brightness: int | None = Field(None, ge=MIN_BRIGHTNESS, le=MAX_BRIGHTNESS, description="percent"),
    ) -> dict:
        path = f"/lights/{room}" + (f"/bulbs/{bulb}" if bulb else "")
        body = {k: v for k, v in {"on": on, "brightness": brightness}.items() if v is not None}
        res = await api.put(path, json=body)
        if res.status_code != 204:
            return {"ok": False, "error": res.text, "actions": []}
        what = f"{bulb} in the {room}" if bulb else f"the {room} lights"
        state = f"to {brightness}%" if brightness is not None else ("on" if on else "off")
        return {"ok": True, "actions": [f"Turned {what} {state}"]}

    return server
