# Session 4 demo script (about 4 minutes)

Setup before recording: two terminals (`python mcp_server/server.py`, `python python/server.py`), the extension reloaded, the Agent page open, role set to **read_only**, `mcp_server/data/trips.json` deleted so it starts empty (`rm -f mcp_server/data/trips.json`). A third terminal with the venv for pytest.

## 1. The idea (20 s)
"Last session my agent had four tools written inside it. Now it has an MCP server: a separate program with about 120 tools. The agent finds tools by searching, so the model never sees the whole catalog. Everything shows in my Chrome plugin."

## 2. Tests first (30 s) - terminal
`python -m pytest mcp_server -q` -> 61 passed.
"None of these call an LLM. They check the contract: which tools exist, what arguments they take, that a read-only caller is refused, and that errors tell the model what to do next. There is a group that tests the agent talking to the real server over HTTP."

## 3. Deferred tools and the meter (30 s) - Agent page
Point at the meter: "The model sees 5 tools. The catalog has 124. Listing everything would cost about 13,600 tokens on every call; deferral sends about 300."
Ask: *Convert 250 km to miles, and tell me what weekday 2026-12-30 is.* Watch the meter grow to 5 + found tools, and the two found tools appear.
"It searched for 'convert km to miles', got three tools back, picked one. It never saw the other 117."

## 4. Safety: refused, approved (45 s)
Ask: *Add a trip to CCU on 2026-12-30.*
"The agent is a read-only caller. The server refused. Look: Refused, in red. This is a rule on the server, not something the model decides, and the model cannot change its role: it comes in a header."
Click **Approve**. "I said yes, and the call is repeated once as editor. The trip is saved."

## 5. A failure the model can recover from (30 s)
Pick ONE and say which in the README:
- Ask: *What is the weather at XYZ?* -> the error lists valid airport codes and says "tell the user it is not supported". Point at the error row: "The error text goes back to the model."
- Or stop the MCP server (Ctrl+C) and ask any trip question -> "The tool server is not reachable ... start it with python mcp_server/server.py". Restart it afterwards.

## 6. The all-in-one prompt (60 s)
Ask: *Find the weather at CCU for my next trip, save it in my trip notes, show it on a dashboard, and email me the summary.*
Narrate as it goes: search -> trip_list (file) -> search -> weather_at_airport (internet, live) -> search -> trip_update (**Approval card: Approve**) -> show_trip_dashboard -> the Prefab dashboard appears in the plugin -> send_email -> final answer.
"Internet, a file I edit, and a UI built with Prefab, all from one sentence. The dashboard is a page Python built with Prefab and the plugin just shows it. The note I approved is in the notes card."

## 7. Close (10 s)
"Stateless MCP, a role the model cannot change, tool search so the context does not blow up, and tests that run without an LLM."

## Title and description
Title: **My AI agent gets its own MCP server: 120 tools, a read-only guard and a Prefab dashboard**

Description: Session 4 of EAG V4. I built a stateless MCP server (FastMCP 4, MCP spec 2026-07-28) for my Wingspan flight-tracker agent: weather from the internet, a trips.json file with CRUD, and a Prefab dashboard shown inside my Chrome extension. The agent finds tools with search instead of loading all 120, write tools are refused for a read-only caller until I approve, errors tell the model what to do next, and 61 contract tests run without an LLM. Code: https://github.com/SpandanPan (flight-tracker)
