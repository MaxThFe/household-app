"""The shopping list as an MCP server, for the voice assistant.

Built fresh for each conversation: its instructions carry the list as it is
right now, and its tools change the list through the app's own endpoints
(the `api` client). Each tool returns {"results": [...], "actions": [...]};
the actions are short lines like "Added 2 l Milk" for the phone to show.
"""

import httpx
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

INSTRUCTIONS = """\
The household's shared shopping list. Name items the way the list already
does: short, with a capital first letter, like "Milk" or "Cherry tomatoes".
Give a quantity only when the user says one, and a unit only for measures like
g, kg or l; plain counts ("a dozen eggs") have no unit. Put food and drink in
"supermarket" and things like cleaning products, toiletries and kitchen roll in
"household", unless the user names a category on the list.

To remove or change items, use the ids from the list below or from the results
of your own tool calls. When several items could match, act on the most likely
one; when nothing on the list matches, change nothing and say so.

The shopping list right now:
{shopping_list}
"""


class Item(BaseModel):
    name: str
    quantity: float | None = None
    unit: str = Field("", description="e.g. g, kg, l, pack; empty if none")
    store: str = Field("supermarket", description="supermarket, household or a category on the list")


def _number(q):
    return int(q) if isinstance(q, float) and q.is_integer() else q


def _describe(item: dict) -> str:
    amount = " ".join(str(x) for x in (_number(item.get("quantity")), item.get("unit")) if x not in (None, ""))
    return f"{amount} {item['name']}".strip()


def _list_for_prompt(shopping: dict) -> str:
    lines = []
    for store, items in shopping["categories"].items():
        for item in items:
            amount = " ".join(str(x) for x in (_number(item["quantity"]), item["unit"]) if x not in (None, ""))
            lines.append(f"- id {item['id']}: {item['name']}" + (f" ({amount})" if amount else "") + f" [{store}]")
    return "\n".join(lines) or "(the list is empty)"


async def shopping_server(api: httpx.AsyncClient) -> MCPServer:
    shopping = (await api.get("/shopping")).json()
    names = {i["id"]: i["name"] for items in shopping["categories"].values() for i in items}
    server = MCPServer("shopping", instructions=INSTRUCTIONS.format(shopping_list=_list_for_prompt(shopping)))

    @server.tool(description="Add one or more items to the shopping list.")
    async def add_items(items: list[Item]) -> dict:
        results, actions = [], []
        for item in items:
            body = item.model_dump(exclude_none=True)
            body = {k: v for k, v in body.items() if v != ""}
            res = await api.post("/shopping", json={**body, "by_assistant": True})
            ok = res.status_code == 201
            results.append({"name": item.name, "ok": ok, **({"id": res.json()["id"]} if ok else {})})
            if ok:
                names[res.json()["id"]] = item.name
                actions.append(f"Added {_describe(body)}")
        return {"results": results, "actions": actions}

    @server.tool(description="Change an item on the list. Leave out the fields to keep as they are.")
    async def update_item(id: int, name: str | None = None, quantity: float | None = None,
                          unit: str | None = None, store: str | None = None) -> dict:
        body = {k: v for k, v in {"name": name, "quantity": quantity, "unit": unit, "store": store}.items()
                if v is not None}
        res = await api.patch(f"/shopping/{id}", json=body)
        if res.status_code != 200:
            return {"results": [{"id": id, "ok": False, "error": res.text}], "actions": []}
        return {"results": [{"id": id, "ok": True, "item": res.json()}],
                "actions": [f"Changed {names.get(id, 'an item')} to {_describe(res.json())}"]}

    @server.tool(description="Remove items from the list by id.")
    async def remove_items(ids: list[int]) -> dict:
        results, actions = [], []
        for item_id in ids:
            res = await api.delete(f"/shopping/{item_id}")
            ok = res.status_code == 204
            results.append({"id": item_id, "ok": ok})
            if ok:
                actions.append(f"Removed {names.get(item_id, f'item {item_id}')}")
        return {"results": results, "actions": actions}

    return server
