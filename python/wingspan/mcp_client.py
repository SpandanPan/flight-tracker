"""The agent's connection to the MCP tool server (mcp_server/server.py).

What is an MCP client? A small piece of code that speaks the MCP protocol to a tool server: "what tools do you have?" and
"run this tool with these arguments". We use FastMCP's `Client` for that. It lives INSIDE the Wingspan server process:
the Chrome plugin never talks MCP, it only talks to the Wingspan server, and this file is how the agent reaches the tools.

The tool server is stateless (MCP spec 2026-07-28): no handshake, no session. So we simply open a connection for each call.

Who is calling? If WINGSPAN_VIEW_TOKEN / WINGSPAN_EDIT_TOKEN are set, we send `Authorization: Bearer <token>`: the view token to read,
the edit token only after you approved a change. Without tokens we fall back to the `X-Wingspan-Role` header (dev mode).
The MODEL cannot choose any of this: it is decided here, in code. Tokens are never written to logs or sent to the model.
"""
from __future__ import annotations

import asyncio
import json
from typing import Optional

DEFAULT_URL = "http://127.0.0.1:8000/mcp"
ROLE_HEADER = "X-Wingspan-Role"

NOT_REACHABLE = ("The tool server is not reachable at {url} ({why}). Do not retry. Tell the user to start it with "
                 "'python mcp_server/server.py', then continue with the local tools (search_flights, calculate, route_distance, send_email).")
NEEDS_FASTMCP = ("The MCP client library is missing or too old (fastmcp needs Python 3.11 or newer). Do not retry. Tell the user to run the agent "
                 "from the Python 3.12 virtual environment, then continue with the local tools.")


def server_url(env: dict) -> str:
    return (env.get("MCP_URL") or DEFAULT_URL).strip()


def _text_of(result) -> str:
    return "".join(getattr(part, "text", "") for part in (result.content or []))


def auth_headers(env: dict, role: str) -> dict:
    token = (env.get("WINGSPAN_EDIT_TOKEN") if role == "editor" else env.get("WINGSPAN_VIEW_TOKEN")) or ""
    return {"Authorization": f"Bearer {token.strip()}"} if token.strip() else {ROLE_HEADER: role}


async def _call(url: str, headers: dict, tool: str, arguments: dict) -> tuple:
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport
    async with Client(StreamableHttpTransport(url, headers=headers), timeout=30) as client:
        result = await client.call_tool(tool, arguments, raise_on_error=False)
    if result.is_error:
        return False, {"error": _text_of(result) or "the tool failed without a message"}
    data = result.data if result.data is not None else None
    if data is None:
        text = _text_of(result)
        try:
            data = json.loads(text)
        except ValueError:
            data = {"text": text}
    return True, data


def call_server_tool(env: dict, role: str, tool: str, arguments: dict) -> tuple:
    """Call one tool on the MCP server. Never raises: returns (ok, result). A failure is {"error": "..."} for the model to read."""
    url = server_url(env)
    try:
        return asyncio.run(_call(url, auth_headers(env, role), tool, arguments))
    except ImportError:
        return False, {"error": NEEDS_FASTMCP}
    except Exception as e:  # connection refused, timeout, bad URL ...
        root = e.exceptions[0] if getattr(e, "exceptions", None) else e   # a connection failure arrives wrapped in an exception group
        return False, {"error": NOT_REACHABLE.format(url=url, why=type(root).__name__)}


def search_tools(env: dict, role: str, query: str) -> tuple:
    """Ask the server which of its (hidden) tools fit a need. Returns (ok, result) where result lists up to 3 tools with their schemas."""
    if not isinstance(query, str) or not query.strip():
        return False, {"error": 'query must be a short description of what you need, e.g. "weather forecast for an airport".'}
    ok, data = call_server_tool(env, role, "search_tools", {"query": query.strip()})
    if not ok:
        return ok, data
    tools = data.get("result", data) if isinstance(data, dict) else data
    if not isinstance(tools, list):
        return False, {"error": "The tool server answered in an unexpected shape. Do not retry; tell the user."}
    if not tools:
        return True, {"tools": [], "note": "No tool matched. Try different words (for example the action and the thing: 'convert km to miles')."}
    return True, {"tools": [{"name": t["name"], "description": t.get("description", ""),
                             "arguments": t.get("inputSchema", {}).get("properties", {}),
                             "required": t.get("inputSchema", {}).get("required", [])} for t in tools],
                  "note": "To use one, call it by its name with those arguments."}


def server_stats(env: dict) -> Optional[dict]:
    """How many tools the model is shown vs how many exist (the meter). None if the server is down."""
    import urllib.request
    url = server_url(env).rsplit("/mcp", 1)[0] + "/stats"
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return json.loads(resp.read().decode())
    except Exception:
        return None


def is_permission_denied(result: dict) -> bool:
    return isinstance(result, dict) and "Permission denied" in str(result.get("error", ""))
