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
