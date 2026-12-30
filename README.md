# Wingspan: Flight Tracker (Chrome extension)

Reads your flight booking emails from Gmail (read-only) and shows a dashboard with:

- Period dropdown (last 3 / 6 / 12 / 18 / 24 / 36 months) and an "Upcoming" toggle
- KPIs: flights, unique routes, total spend (net of refunds), average fare, distance flown
- A **hero banner** with your travel story, **Highlights** (longest flight, home base, busiest month, earliest take-off…) and **passport stamps** for every city
- **Map of India** (real country + state boundaries) with your routes drawn as animated arcs (it zooms out if you flew abroad), plus a **flights-per-route** ranking (directional, or "both ways")
- **Airline** breakdown, switchable between flights, spend and distance
- **Booking platform** breakdown (ixigo, MakeMyTrip, SmartBuy · Goibibo, IndiGo direct…), by bookings or spend
- **Direct vs connecting** journeys, with layover airports
- Month-by-month spend and flight chart
- Full trips table with search, sort, Gmail links, a hide button per row, and CSV export
- Themes: Midnight (default), Aurora, Ember, Ocean, Noir, Daylight

Only bookings where the **traveller name** (default "Spandan Pan") appears as a passenger are counted.
Bookings you made for other people are listed separately and not counted.

## Session 2: LLM features (all in Python)

Every model call, prompt, Pydantic validation, retry, benchmark and results table runs in **Python**
(`python/server.py`, standard library + Pydantic v2, no SDKs). The extension only shows what the server streams back,
and it never sees an API key.

```
Chrome extension ──POST /ai/ask, /ai/wrapped, /ai/extract, /bench──▶ python/server.py (127.0.0.1:8787)
   (Gmail sync, charts, map,          ◀── Server-Sent Events: request · attempt · delta · done      │
    replay, request/response boxes)                                                        Gemini Flash / Claude Haiku
                                                                                           (urllib + SSE, streaming)
```

| Piece | File | What it does |
|---|---|---|
| Secrets | `.env` (git-ignored), `.env.example`, `python/wingspan/config.py` | Keys, models, prices. Only the server reads keys; the extension reads just the Gmail settings and the server URL. |
| Streaming | `python/wingspan/providers.py` | Gemini `streamGenerateContent?alt=sse` and Claude `/v1/messages` streams over `urllib`. Each chunk is forwarded to the browser as it arrives. |
| Structured output | `python/wingspan/schemas.py` | Pydantic models `Booking`, `Answer`, `Wrapped`. The JSON Schema each provider gets (Gemini `responseFormat`, Claude `output_config.format`) is generated from them. |
| Validate + retry | `python/wingspan/runner.py` | `run_structured()`: stream → parse → validate with Pydantic → on failure, retry **once** with the model's reply and the exact Pydantic errors. |
| Prompts | `python/wingspan/prompts.py` | System prompts and prompt builders for each feature. |
| Baseline | `python/wingspan/tasks.py`, `bench.py`, `report.py` | 14 synthetic tasks with gold answers, scoring, the short and full results tables. |
| Server | `python/server.py` | `/ai/*` and `/bench` (streamed), `/health`, `/tasks`, `/calls`, `/validate`, `/schema/<name>`. |
| CLI | `python/run_eval.py` | The baseline from a terminal. |

Pydantic checks more than a JSON Schema can: real calendar dates and times, origin ≠ destination, a non-flight
email has no flights/PNRs/price, INR/km answers are numbers, routes look like `BLR-CCU`, story chapters in date order.
A retry message looks like `$.segments[0].date: day is out of range for month`.

### Streaming features in the dashboard

1. **Ask Wingspan:** ask anything about the flights on screen. The answer streams in word by word, then key figures,
   the PNRs it used and follow-up questions appear once Pydantic accepts the reply. Toggle Gemini/Claude.
2. **Your flying year:** *Play my flying year* opens a full-screen, Spotify-Wrapped-style review of the period. Title,
   persona and story stream in live; chapters and superlatives animate in once the JSON validates.
   **← Back to Wingspan** (or Esc, or the browser's Back button) returns to the dashboard.
3. **AI email reader:** booking emails the rule-based parser can't read go to `/ai/extract`.

Each feature shows two boxes side by side, **→ Sent to the model** (the exact request JSON, key hidden) and
**← Streaming response**, filling in in parallel. Every live call is recorded, and **▶ Replay** plays it back at
**0.5× / 1× / 2× / 4× / 5×** with no model call (handy for demo videos). Drag the **timeline** to jump to any moment (a green tick marks the first token, amber a retry), pause/resume, and tick **Skip waits** to play long silences, such as a minute waiting for the first token, in under a second; the clock still shows the recorded time. The **AI calls · short table** card shows
success, valid-JSON rate, latency and cost per model from the server's call log (`python/data/calls.jsonl`).

### Setup

```bash
cd flight-tracker
cp .env.example .env                      # add GEMINI_API_KEY and/or ANTHROPIC_API_KEY
pip install -r python/requirements.txt    # pydantic
python python/server.py                   # leave it running
```

Then reload the extension in `chrome://extensions`. Three models are wired in: Gemini Flash (`GEMINI_MODEL`), Gemini Flash-Lite (`GEMINI_LITE_MODEL`, same `GEMINI_API_KEY`, free tier) and Claude Haiku (`ANTHROPIC_API_KEY`). The benchmark skips any model without a key. Settings → *Python AI server* shows whether it's connected
and which keys it found. The server re-reads `.env` on every request, so key changes need no restart.

### Running the baseline

- **In Chrome:** Dashboard → **Benchmark**. Watch each task's request and reply stream side by side while the short
  table fills in; download `results.md` / `.csv` / `.json`. Replay any saved run at 0.5×–5×. **← Back to Wingspan** returns.
- **From a terminal:** `python python/run_eval.py` (options: `--providers gemini,gemini_lite`, `--tasks x5,q1`, `--mode prompt`).

Both write `eval/results/results.md` (short table + full table + per task), `results.csv` and `results.json`.

The task set is synthetic: invented names/PNRs in the real formats Wingspan sees: 9 extraction emails (ixigo,
IndiGo connecting, MakeMyTrip for another passenger, SmartBuy fare breakup, Yatra "list price vs you paid",
Air India Express, IndiGo schedule change, a hotel voucher that must be rejected, a round trip with two PNRs) and
5 questions over a fixed history with known answers. **Success** = Pydantic-valid **and** correct content.

### Results

Run the benchmark and paste the short table from `eval/results/results.md` here.

| Model | Tasks | Success | Valid JSON (1st try → after retry) | Avg latency | Cost |
|---|---|---|---|---|---|
| gemini-3.5-flash | 14 | | | | |
| gemini-3.1-flash-lite | 14 | | | | |
| claude-haiku-5-5 | 14 | | | | |

## Session 3: Agent (the LLM calls tools in a loop)

The agent is plain Python, no framework: `python/wingspan/agent.py` (the loop) and `python/wingspan/agent_tools.py` (the tools). Each turn the model returns one validated JSON step (a thought, then either a tool call or the final answer). Python runs the tool and appends the result to the message list, and the next LLM call carries the whole history: question, reply, tool result, reply, tool result, ..., final answer.

**Tools** (each has a name, a described schema and an error message that says how to fix the call):

| Tool | What it does | Why an LLM alone would get it wrong |
|---|---|---|
| `search_flights` | Looks up the real bookings (filters: year, airline, platform, origin, destination, cancelled) | It can't see your bookings |
| `calculate` | Exact arithmetic (safe expression evaluator) | It guesses sums |
| `route_distance` | Great-circle km between two airports plus a rough CO2 estimate | It makes up distances |
| `send_email` | Emails a short report to your own Gmail (SMTP with an App Password from `.env`; it has no "to" argument) | It can't send anything |

**Guardrails in the loop** (`agent.py`): (1) a final answer is rejected if the agent used no tool at all (in Session 3 this was "if `search_flights` was never called"; Session 4 widened it so trip and weather questions work); (2) a final answer is rejected if it contains a number that no tool result produced; (3) an email is blocked (not sent) if its text has a number that no tool produced. A rejected reply stays in the history, followed by a `REJECTED:` message, so the model sees its mistake.

**Email setup:** turn on 2-Step Verification in your Google account, create an App Password at https://myaccount.google.com/apppasswords, then add `SMTP_USER=you@gmail.com` and `SMTP_APP_PASSWORD=...` to `.env` (the server re-reads `.env` on every request). `EMAIL_DRY_RUN=1` saves emails to `agent_logs/outbox/` instead of sending them.

**Run it:** `python3 python/run_agent.py "your question"` (default model `gemini-3.1-flash-lite`, change with `--provider`), or open **Agent** in the dashboard to watch the reasoning chain and the growing message list. Every run is saved as a log in `agent_logs/`.

### Examples and which tool the agent used

Every run is saved in [`agent_logs/`](agent_logs/) (question, each thought, tool call and result, guardrail rejections, the exact messages sent on the last call, system prompt, tokens, cost). Model: `gemini-3.1-flash-lite`.

| # | Question | Tools used, in order | What to look at | Log |
|---|---|---|---|---|
| 1 | *What is my total spend, and how much CO2 did my IndiGo flights cause?* | `search_flights` -> `calculate` -> `calculate` -> `calculate` (3 calls) | Step 1 fetched all bookings, cancelled ones included. Step 2 mixed spend and CO2 in one expression. **Guardrail 2 rejected the answer** because its numbers were in no tool result, so the model split them into two `calculate` calls and answered (6 LLM calls, 11.9 s) | [20261225-141624.md](agent_logs/20261225-141624.md) |
| 2 | *How far is BLR to LHR?* | `route_distance` (**error**) -> `search_flights` | `route_distance` returned a helpful error listing the known airport codes, and the model read it and changed plan. **Guardrail 1** also made it call `search_flights` before it could answer. It ended honestly: it has no distance for LHR (4 LLM calls, 8.7 s) | [20261225-142046.md](agent_logs/20261225-142046.md) |
| 3 | *Email me my total spend and the CO2 of my IndiGo flights* (synthetic demo bookings) | `search_flights` -> `calculate` x3 -> `send_email` | Spend (68,462) and CO2 (952.08 kg) each came from their own `calculate` call, and the email used exactly those numbers. The email really arrived in Gmail (6 LLM calls, 18.7 s) | [20261225-142549.md](agent_logs/20261225-142549.md) |
| 4 | *Which airline did I fly the most and send the details in an email to me* | `search_flights` -> `send_email` (**blocked**) -> `calculate` -> `send_email` (sent) | The model drafted an email containing "14", a number no tool had produced. **Guardrail 3 blocked the email** and told it to get the number from `calculate`. It did, then the email was sent. The run then stopped on a Gemini read timeout before the final answer (the log keeps the full history) | [20261225-142538.md](agent_logs/20261225-142538.md) |
| 5 | Same question as #1, run in the terminal on the synthetic demo bookings | `search_flights` -> `calculate` | Step 1 answered at once with made-up numbers (₹49,000, 324 kg) and **guardrail 1 rejected it**. Screenshot below | see below |

Known limitations, found while testing:
- (Session 3 only) guardrail 1 used to make the agent call `search_flights` even for a question that has nothing to do with the user's flights (example 2). Session 4 relaxed it to "use any tool".
- The guardrails prove that every number in an answer came from a tool. They do not prove the model copied the *inputs* of a `calculate` call correctly (it types the amounts and km itself).
- Guardrail 3 is satisfiable by a trick: in example 4 the model got its "14" by asking `calculate` for `1 + 1 + ... + 1` (fourteen ones). The number now comes from a tool, but the counting was still done by the model, so the guardrail proves where a number came from, not that it is right.
- A Gemini read timeout can end a run in the middle (example 4); the agent stops with a clear message and the log is still saved.

Example 3, terminal output (the agent calculates spend and CO2 with separate `calculate` calls, then `send_email`; the recipient address is hidden here):

![Terminal output of the email run](docs/agent-email-run.png)

Example 5, terminal output (an earlier version of the agent: it gave 950.88 kg where the exact value is 952.08, which guardrail 2 now rejects):

![Terminal output of the agent run](docs/agent-terminal-run.png)

## Session 4: an MCP server, deferred tool search, a Prefab UI

The agent now talks to its own **MCP server** (`mcp_server/`), a trip planner built with FastMCP 4 on the **stateless MCP spec (2026-07-28)**: there is no handshake and no session, every request carries its own protocol version and capabilities, and `mcp_server/data/trips.json` is the only memory. `mcp_server/raw_http_demo.py` talks to it with nothing but `urllib`, to show what goes over the wire.

```
Chrome plugin (Agent page) --HTTP--> Wingspan Python server (agent loop + LLM)
                                          |  fastmcp.Client, header X-Wingspan-Role
                                          v
                                    MCP server (mcp_server/server.py, port 8000)
                                          |-- /mcp        the MCP endpoint
                                          |-- /dashboard  the Prefab page the plugin shows in an iframe
                                          '-- /stats      tool counts for the meter
```

### What the assignment asked for, and where it is

| Requirement | Where |
|---|---|
| Internet tool | `weather_at_airport`: live forecast from Open-Meteo (`mcp_server/weather.py`) |
| CRUD on a local file | `trip_add`, `trip_list`, `trip_get`, `trip_update`, `trip_delete` on `mcp_server/data/trips.json` (`trips_store.py`, atomic writes) |
| UI made with Prefab | `show_trip_dashboard` builds a Prefab dashboard (`dashboard.py`); the plugin shows it on the Agent page |
| One prompt that needs all three | *"Find the weather at CCU for my next trip, save it in my trip notes, and show it on a dashboard."* (add *"...and email me the summary"* to also use `send_email`) |
| A data-changing tool refused for a read-only caller | `trip_add`, `trip_update`, `trip_delete` need role `editor`; the agent runs as `read_only` and a human clicks **Approve** in the plugin, which repeats the call once as editor. `trip_delete` also needs `confirm=true`. With tokens set in `.env` (`WINGSPAN_VIEW_TOKEN`, `WINGSPAN_EDIT_TOKEN`) the caller proves its role with `Authorization: Bearer <token>`: the view token reads, the edit token also writes, and a missing or wrong token stops every tool. Without tokens the server runs in dev mode and trusts the `X-Wingspan-Role` header |
| Errors tell the model what to do next | every failure is a `ToolProblem` with a next step (examples below); **failure shown in the video:** *(fill in: which one you showed)* |
| 3 or more contract tests, no LLM, one on permission or error | `mcp_server/tests/`: 79 tests (below) |

### The model can design the UI too (optional)

`show_trip_dashboard` is a fixed layout filled with live data. `design_trip_ui` goes further: the **LLM writes Prefab Python code** (after looking components up with `search_prefab_components`), a sandbox runs it (FastMCP's GenerativeUI machinery: Pyodide inside Deno, no network, no files) and the result is shown in the plugin the same way, in dark mode. It needs **Deno** (`brew install deno`; the first run downloads Pyodide, so it needs internet once). Without Deno the tool says so and points the model back to `show_trip_dashboard`. If the model's code has an error, the error text goes back to it so it can fix the code. The sandbox itself could not be run in my test environment, so the tests replace it with plain `exec` and check everything around it.

### Trips on the home page

Trips the agent saves also show on the dashboard's home page: a **Trips saved** tile, and amber diamonds on the *Month by month* chart (hover for the list; months with only a trip are added to the chart). The page reads them from the tool server's read-only `GET /trips` and refreshes when you come back to the tab and every 30 seconds. If the tool server is off the tile says so.

### Deferred tool calling

The server has 120 tools (7 real ones plus 113 small helpers: airport facts, distances, unit converters, date and text helpers). The model is shown only **`search_tools`** and **`call_tool`**. It describes what it needs, gets the 3 best matches with their argument schemas, and calls one. The Agent page shows a live meter ("the model sees 8 tools, the catalog has 124") and the token cost of listing everything versus deferring (about 13,600 versus 300 tokens per call). Ranking is BM25 (keywords, free). Set `TOOL_SEARCH=llm` in `.env` to let a small Gemini model rank instead; if it fails the server falls back to BM25. Every agent log (`agent_logs/*.md`) has a **Deferred tool calling** section: how many searches and proxy calls, what was asked, what each search returned, which role ran each call, and the token cost with versus without deferral. The Agent page marks each step as "Door 1 of 2: search_tools" or "Door 2 of 2: call_tool". The agent refuses to call a tool that search never returned. The role check still applies to hidden tools, so deferral is not a back door.

### Contract tests (`python -m pytest mcp_server -q`, no LLM and no internet)

- `test_contract.py`: tool names, argument schemas, descriptions; CRUD round trip; **a read-only caller is refused on every write tool and the file is untouched**; an unknown role is rejected; delete needs `confirm`; each error message says what to do next; stateless (a new connection sees the saved data).
- `test_tool_search.py`: only two tools are advertised; search finds the right tool for 7 queries; deferral cuts the context by more than 20x; the permission check holds through `call_tool`; the optional LLM ranker works, and falls back when it fails or talks nonsense (faked LLM).
- `test_dashboard.py`: the next trip is chosen correctly; the Prefab page is served and contains the data; bad page ids get 404; a weather outage does not break the page.
- `test_agent_connection.py` **(agent to MCP server)**: the client finds and calls tools over real HTTP; the role travels as a header, not an argument; the server being down gives an error that says how to start it; an undiscovered tool is refused before it reaches the server; refused, denied and approved flows; the all-in-one trip task end to end with a scripted LLM.

### Examples of errors the model can act on

| Situation | What the model is told |
|---|---|
| No token, or a wrong one (tokens on) | "Authentication required ... Do not retry. Tell the user to set WINGSPAN_VIEW_TOKEN and WINGSPAN_EDIT_TOKEN in the .env file ..." |
| Read-only caller tries `trip_add` | "Permission denied: trip_add changes data ... Do not retry. Tell the user that an editor must approve this change, then continue with read-only tools" |
| Unknown airport | The list of valid codes, and "tell the user it is not supported" |
| Date more than 16 days away | The date range the weather service covers, and to leave the date out |
| Weather service down | "Try once more; if it fails again, tell the user and continue without weather" |
| Tool server not running | "Start it with `python mcp_server/server.py`, then continue with the local tools" |

### Run it

```
python3.12 -m venv .venv && source .venv/bin/activate        # FastMCP 4 needs Python 3.11 or newer
pip install -r mcp_server/requirements.txt -r python/requirements.txt
python -m pytest mcp_server -q                               # 79 passed
python mcp_server/server.py                                  # terminal 1: the tool server (port 8000)
python python/server.py                                      # terminal 2: the Wingspan server (port 8787)
```

Reload the extension, open **Agent**, and pick a trip question. Or from the terminal: `python python/run_agent.py "Add a trip to CCU on 2026-12-30"` (it asks before approving writes; `--role editor` or `--approve yes` skip that).

### Logs of real runs

*(Add the real logs from `agent_logs/` here after recording: the all-in-one prompt, a refused-then-approved write, and one failure.)*

## Install

1. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, and pick this `flight-tracker` folder.
2. Click the Wingspan toolbar icon to open the dashboard, then open **Settings** (gear icon) and copy the **redirect URI** shown there.
3. In the [Google Cloud Console](https://console.cloud.google.com/):
   - Create a project, then go to **APIs & Services → Library** and enable **Gmail API**.
   - **OAuth consent screen**: choose External and add `spandanpan@gmail.com` under **Test users**.
   - **Credentials → Create credentials → OAuth client ID**, application type **Web application**,
     and add the redirect URI from step 2 under *Authorized redirect URIs*.
4. Paste the Client ID into Settings, click Save, then click **Sync Gmail**.

The redirect URI depends on the extension ID, which comes from the folder path. If you move the folder,
update the redirect URI in Google Cloud.

## How it works

| File | Role |
|---|---|
| `lib/gmail.js` | OAuth via `chrome.identity.launchWebAuthFlow` (scope `gmail.readonly`), searches and fetches messages |
| `lib/parser.js` | Rule-based extraction: segments, PNR, booking IDs, fares, refunds, cancellations, passenger check, journeys |
| `lib/india.js` | India boundary (datameet) and state borders (datta07/INDIAN-SHAPEFILES), simplified |
| `lib/airports.js` | ~150 airports (IATA, city, coordinates) and airline codes |
| `dashboard.*` | The dashboard UI (no external libraries) |

How emails are combined:
- Emails are de-duplicated by **PNR** (every PNR in an email is kept, so a two-airline round trip merges correctly) and booking ID, so an ixigo confirmation, its invoice email
  (which holds the price), and the airline's own itinerary become one booking. As a final safety net, the same
  flight number on the same date is never counted twice.
- The fare paid on the travel site is preferred over the airline's fare.
- IndiGo schedule-change emails ("6E-2356/ 837, on 28 Jun, SXR-DEL/DEL-BLR") replace the affected journey, and
  pre-flight notices reveal through-flight stops (e.g. 6E 2356 SXR → IXJ → DEL).
- Cancellation and refund emails mark the booking as cancelled and subtract the refund.
- If there's no confirmation email, a booking can still be found from airline check-in or seat emails.
  These are tagged *inferred*.

Everything (cached emails and settings) lives in `chrome.storage.local` in your browser. Gmail data goes only to
Google's APIs; for the AI features, the bookings on screen (or an unreadable email) go to your local Python server,
which sends them to the provider you picked. Use **Clear cached data** in Settings to wipe it.

## Supported email formats

Tested against: ixigo flight confirmations and invoices, HDFC SmartBuy (Goibibo) confirmations,
MakeMyTrip e-tickets, IndiGo itineraries (including connecting flights and revised itineraries),
and Akasa Air check-in, seat and tax-invoice emails. Other airlines and travel sites use a generic parser
(flight code, then IATA codes and a date). Emails that look like bookings but can't be read are listed
under the trips table.
