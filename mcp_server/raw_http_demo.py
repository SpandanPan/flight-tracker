"""MCP is just HTTP + JSON. This script talks to the server with NO MCP library, using only Python's standard library.

Start the server first:   python3 mcp_server/server.py
Then run this:            python3 mcp_server/raw_http_demo.py

Notice what is missing: there is no "initialize" call and no session id. That is what "stateless" means.
Instead, EVERY request carries its own envelope (_meta): the protocol version and what the client can do.
"""
import json
import urllib.request

URL = "http://127.0.0.1:8000/mcp"
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}


def rpc(method, params=None, tool=None, role=None):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2026-07-28",
        "Mcp-Method": method,
    }
    if tool:
        headers["Mcp-Name"] = tool
    if role:
        headers["X-Wingspan-Role"] = role  # our own header: who is calling
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": META}}
    request = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())["result"]


print("1. tools/list  (what can this server do?)")
for tool in rpc("tools/list")["tools"]:
    print("   -", tool["name"])

print("\n2. trip_add as a READ-ONLY caller (no role header)")
result = rpc("tools/call", {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}}, tool="trip_add")
print("   isError:", result["isError"])
print("   message:", result["content"][0]["text"])

print("\n3. the same call as an EDITOR")
result = rpc("tools/call", {"name": "trip_add", "arguments": {"destination": "CCU", "date": "2026-12-30"}}, tool="trip_add", role="editor")
print("   isError:", result["isError"])
print("   trip:", result["content"][0]["text"][:120], "...")
