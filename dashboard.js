/* Wingspan dashboard: sync Gmail -> parse -> aggregate -> render. */
(() => {
  const P = self.FT_PARSER, G = self.FT_GMAIL, AP = self.FT_AIRPORTS;
  const $ = (id) => document.getElementById(id);
  const SVGNS = "http://www.w3.org/2000/svg";
  const DEFAULT_EMAIL = "spandanpan@gmail.com";

  const state = {
    settings: { email: DEFAULT_EMAIL, traveller: "Spandan Pan", clientId: "", provider: "", aiRead: true },
    envInfo: { env: {}, envFileFound: false, fromFile: {} },
    view: { period: 18, theme: "midnight", upcoming: false, mergeDir: false, airlineMetric: "flights", platformMetric: "bookings", sort: { key: "date", dir: -1 }, search: "" },
    msgs: {}, synced: null, excluded: [], all: [], others: [], unparsed: [], data: null,
  };

  // ---------- saved trips (from the MCP tool server; the agent adds them) ----------
  const MCP_BASE = "http://127.0.0.1:8000";
  state.trips = { online: false, list: [] };
  async function loadTrips() {
    try {
      const ctl = new AbortController(); const timer = setTimeout(() => ctl.abort(), 2500);
      const r = await fetch(`${MCP_BASE}/trips`, { signal: ctl.signal, cache: "no-store" }); clearTimeout(timer);
      const j = await r.json();
      state.trips = { online: true, list: Array.isArray(j.trips) ? j.trips : [] };
    } catch (_) { state.trips = { online: false, list: [] }; }
    if (state.data) { renderKPIs(state.data); renderTimeline(state.data); }
  }
  const nextTrip = () => {
    const up = state.trips.list.filter((t) => t.date >= todayIso()).sort((a, b) => a.date.localeCompare(b.date));
    return up[0] || null;
  };
  // months that have a flight OR a saved trip, with no gaps, so a trip next month still shows on the chart
  function monthsWithTrips(months) {
    if (!state.trips.list.length) return months;
    const keys = [...months.map((m) => m.key), ...state.trips.list.map((t) => t.date.slice(0, 7))].sort();
    const byKey = new Map(months.map((m) => [m.key, m]));
    const out = []; let [y, m] = keys[0].split("-").map(Number); const [ey, em] = keys[keys.length - 1].split("-").map(Number);
    while (y < ey || (y === ey && m <= em)) {
      const key = `${y}-${String(m).padStart(2, "0")}`;
      out.push(byKey.get(key) || { key, spend: 0, flights: 0 });
      if (++m > 12) { m = 1; y++; }
    }
    return out;
  }

  // ---------- formatting ----------
  const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
  const fmtINR = (v) => (v == null ? "—" : inr.format(v));
  const fmtCompactINR = (v) => {
    if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)}Cr`;
    if (v >= 1e5) return `₹${(v / 1e5).toFixed(2)}L`;
    return inr.format(v);
  };
  const fmtNum = (v) => new Intl.NumberFormat("en-IN").format(Math.round(v));
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const fmtDate = (iso) => { const [y, m, d] = iso.split("-"); return `${+d} ${MON[+m - 1]} ${y}`; };
  const city = (c) => AP.airportInfo(c).city;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const todayIso = () => new Date().toISOString().slice(0, 10);
  const color = (i) => `var(--c${(i % 8) + 1})`;

  // ---------- storage ----------
  async function load() {
    const s = await chrome.storage.local.get(["ft_settings", "ft_view", "ft_msgs", "ft_synced", "ft_excluded"]);
    Object.assign(state.settings, s.ft_settings || {});
    Object.assign(state.view, s.ft_view || {});
    state.msgs = s.ft_msgs || {};
    state.synced = s.ft_synced || null;
    state.excluded = s.ft_excluded || [];
  }
  const saveView = () => { const { sort, search, ...v } = state.view; return chrome.storage.local.set({ ft_view: v }); };
  const saveMsgs = () => chrome.storage.local.set({ ft_msgs: state.msgs });

  // ---------- status ----------
  function status(text, pct, isError) {
    const bar = $("statusBar");
    if (text == null) { bar.hidden = true; return; }
    bar.hidden = false;
    bar.classList.toggle("error", !!isError);
    $("statusText").textContent = text;
    $("progressFill").style.width = `${pct == null ? 100 : pct}%`;
  }

  // ---------- .env + settings ----------
  const clientId = () => state.settings.clientId || state.envInfo.env.GOOGLE_OAUTH_CLIENT_ID || "";
  const account = () => state.settings.email || state.envInfo.env.GMAIL_ACCOUNT || "";
  const currentProvider = () => state.settings.provider || state.envInfo.env.DEFAULT_PROVIDER || "gemini";
  async function refreshEnv() { state.envInfo = await self.FT_ENV.loadEnv(); return state.envInfo; }
  // ---- the Python AI server (python/server.py) ----
  async function pingServer() {
    try { state.health = await self.FT_BACKEND.health(); }
    catch (_) { state.health = null; }
    renderServerStatus();
    return state.health;
  }
  const modelFor = (p) => {
    const id = ["gemini", "gemini_lite", "claude"].includes(p) ? p : "gemini";
    const h = state.health && state.health.providers[id];
    return h ? h.model : { gemini: "Gemini Flash", gemini_lite: "Gemini Flash-Lite", claude: "Claude Haiku" }[id];
  };
  function renderServerStatus() {
    const el = $("serverStatus"); if (!el) return;
    const h = state.health;
    if (!h) {
      el.innerHTML = `<span style="color:var(--bad)">● Not running</span> at <code>${esc(self.FT_BACKEND.url())}</code>. In the extension folder run <code>pip install -r python/requirements.txt</code> once, then <code>python python/server.py</code>.`;
      return;
    }
    const g = h.providers.gemini, gl = h.providers.gemini_lite || { model: "–" }, c = h.providers.claude;
    if (self.FT_BACKEND.outdated(h.version)) {
      el.innerHTML = `<span style="color:var(--bad)">● Out of date</span>: the running server is version ${esc(h.version)}, this extension needs ${esc(self.FT_BACKEND.MIN_SERVER)}. Stop it (Ctrl+C) and run <code>python python/server.py</code> again.`;
      return;
    }
    el.innerHTML = `<span style="color:var(--good)">● Connected</span> · server ${esc(h.version)} · Pydantic ${esc(h.pydantic)}<br>Gemini: <b>${esc(g.model)}</b> and <b>${esc(gl.model)}</b> ${g.key ? "key ✓" : '<span style="color:var(--bad)">no GEMINI_API_KEY</span>'}<br>Claude: <b>${esc(c.model)}</b> ${c.key ? "key ✓" : '<span style="color:var(--bad)">no ANTHROPIC_API_KEY</span>'}${h.env_file ? "" : "<br>No .env file yet: <code>cp .env.example .env</code> and add your keys."}`;
  }

  // ---------- sync ----------
  async function token(interactive) {
    return G.getToken({ clientId: clientId(), email: account(), interactive });
  }

  let syncing = false;
  async function sync() {
    if (syncing) return; // one sync (and one Google sign-in) at a time
    if (!clientId()) { openDrawer(); status("Add your Google OAuth Client ID (Settings, or GOOGLE_OAUTH_CLIENT_ID in .env) to connect Gmail.", 0, true); return; }
    syncing = true;
    const btn = $("syncBtn");
    btn.disabled = true; btn.classList.add("spin");
    try {
      status("Connecting to Gmail…", 5);
      let tok;
      try { tok = await token(false); }
      catch (e) {
        if (/already open/.test(e.message)) throw e;
        status("Opening Google sign-in…", 8);
        tok = await token(true);
      }
      const run = async (t) => {
        const prof = await G.profile(t);
        $("accountLabel").textContent = `Connected · ${prof.emailAddress}`;
        if (account() && prof.emailAddress.toLowerCase() !== account().toLowerCase()) {
          await G.signOut();
          throw new Error(`Signed in as ${prof.emailAddress}, but Settings says ${account()}. Sync again and pick the right account.`);
        }
        const months = Math.max(state.view.period, 1);
        status("Searching Gmail for flight emails…", 10);
        const ids = await G.listIds(P.gmailQuery(months), t);
        const fresh = ids.filter((id) => !state.msgs[id]);
        status(`Found ${ids.length} travel emails · reading ${fresh.length} new`, 15);
        let failed = 0, sinceSave = 0, slowUntil = 0;
        G.setRateLimitListener((ms) => { slowUntil = Date.now() + ms; });
        await G.pool(fresh, 3, (id) => G.getMessage(id, t), async (d, n, m) => {
          if (m) { state.msgs[m.id] = m; if (++sinceSave >= 25) { sinceSave = 0; await saveMsgs(); } } else failed++;
          const wait = slowUntil > Date.now() ? ` · Gmail asked us to slow down, pausing ${Math.ceil((slowUntil - Date.now()) / 1000)}s` : "";
          status(`Reading emails… ${d}/${n}${wait}`, 15 + (75 * d) / n);
        });
        await saveMsgs();
        if (failed) state.syncWarning = `${failed} email${failed > 1 ? "s" : ""} couldn't be read this time (Gmail rate limit). Click Sync again in a minute to fetch the rest; nothing is re-downloaded.`;
        else state.syncWarning = "";
        await llmFallback();
        state.synced = { months: Math.max(months, state.synced?.months || 0), at: Date.now() };
        await chrome.storage.local.set({ ft_synced: state.synced });
      };
      try { await run(tok); } catch (e) { if (e.message === "AUTH") await run(await token(true)); else throw e; }
      recompute();
      const d = state.data;
      if (state.syncWarning) status(`Synced ${d.flights} flights so far. ${state.syncWarning}`, 100, true);
      else { status(`Synced · ${d.flights} flights across ${d.routes.length} routes in the selected period`, 100); setTimeout(() => status(null), 4000); }
    } catch (e) {
      console.error(e);
      const msg = e.message === "RATE" || /quota/i.test(e.message || "")
        ? "Gmail's per-minute limit was reached. Emails read so far are saved — wait a minute and click Sync again to continue."
        : e.message || String(e);
      await saveMsgs();
      recompute();
      status(msg, 100, true);
    } finally {
      syncing = false;
      btn.disabled = false; btn.classList.remove("spin");
    }
  }

  // Booking emails the rules couldn't read go to the Python server (/ai/extract), which asks Gemini Flash or
  // Claude Haiku for a Booking JSON, validates it with Pydantic and retries once with the errors if needed.
  async function llmFallback() {
    if (!state.settings.aiRead) return;
    if (!(await pingServer())) return;
    const { unparsed } = P.buildBookings(Object.values(state.msgs), { traveller: state.settings.traveller });
    const todo = unparsed.filter((u) => !state.msgs[u.id].llm);
    if (!todo.length) return;
    const provider = currentProvider(), model = modelFor(provider);
    let done = 0, chars = 0;
    await G.pool(todo, 2, async (u) => {
      const m = state.msgs[u.id];
      try {
        const res = await self.FT_BACKEND.run("extract", {
          email: { date: new Date(m.date).toISOString().slice(0, 10), from: m.from, subject: m.subject, body: m.text.slice(0, 12000) },
        }, {
          provider,
          onText: (d) => { chars += d.length; status(`AI is reading ${todo.length} unrecognised email${todo.length > 1 ? "s" : ""} with ${model}… ${done}/${todo.length} · ${chars.toLocaleString()} chars streamed`, 92); },
        });
        m.llm = res.ok ? self.FT_SHAPE.bookingToParserLLM(res.data) : { segments: [], error: res.error };
        m.llmMeta = { model: res.model, ok: res.ok, retried: res.retried, latencyMs: Math.round(res.latencyMs), costUSD: res.costUSD };
      } catch (e) { /* server stopped mid-way: leave the email for next time */ }
    }, (d) => { done = d; });
    await saveMsgs();
    renderCallLog();
  }

  // ---------- aggregate ----------
  function recompute() {
    const { bookings, others, unparsed } = P.buildBookings(Object.values(state.msgs), { traveller: state.settings.traveller });
    state.all = bookings;
    state.others = others;
    state.unparsed = unparsed;
    state.data = aggregate();
    render();
  }

  function periodBounds() {
    const d = new Date();
    d.setMonth(d.getMonth() - state.view.period);
    return { from: d.toISOString().slice(0, 10), to: state.view.upcoming ? "9999-12-31" : todayIso() };
  }

  function aggregate() {
    const { from, to } = periodBounds();
    const excluded = new Set(state.excluded);
    const inRange = state.all.filter((b) => b.date >= from && b.date <= to);
    const list = inRange.filter((b) => !excluded.has(b.key));
    const hidden = inRange.filter((b) => excluded.has(b.key));
    const today = todayIso();

    const airlines = new Map(), platforms = new Map(), routes = new Map(), months = new Map(), airports = new Map();
    const conn = { direct: { n: 0, spend: 0, priced: 0 }, connecting: { n: 0, spend: 0, priced: 0 }, layovers: new Map(), trips: [] };
    const segsLive = [];
    let flights = 0, km = 0, spend = 0, refunds = 0, priced = 0, pricedFlights = 0, cancelled = 0, upcoming = 0, unpriced = 0;
    const bump = (map, k, init) => { if (!map.has(k)) map.set(k, init()); return map.get(k); };

    for (const b of list) {
      const live = b.status !== "cancelled";
      if (!live) cancelled++;
      if (b.date > today) upcoming++;
      const segSpend = b.netSpend != null ? b.netSpend / b.segments.length : 0;
      if (b.netSpend != null) { spend += b.netSpend; refunds += b.refund; priced++; if (live) pricedFlights += b.segments.length; } else unpriced++;

      const pl = bump(platforms, b.platform, () => ({ name: b.platform, bookings: 0, spend: 0, priced: 0 }));
      pl.bookings++; if (b.netSpend != null) { pl.spend += b.netSpend; pl.priced++; }

      const mk = b.date.slice(0, 7);
      const mo = bump(months, mk, () => ({ key: mk, spend: 0, flights: 0 }));
      if (b.netSpend != null) mo.spend += b.netSpend;

      if (live) for (const j of b.journeys) {
        const bucket = j.direct ? conn.direct : conn.connecting;
        bucket.n++;
        if (b.netSpend != null) { bucket.spend += segSpend * j.segments.length; bucket.priced++; }
        if (!j.direct) {
          for (const v of j.via) conn.layovers.set(v, (conn.layovers.get(v) || 0) + 1);
          conn.trips.push({ date: j.segments[0].date, from: j.from, to: j.to, via: j.via, flights: j.segments.map((x) => x.flight) });
        }
      }

      for (const s of b.segments) {
        const name = AP.AIRLINES[s.airlineCode] || s.airlineCode;
        const al = bump(airlines, name, () => ({ name, flights: 0, spend: 0, km: 0, priced: 0 }));
        al.spend += segSpend;
        if (b.netSpend != null) al.priced++;
        if (!live) continue;
        const d = AP.haversineKm(s.from, s.to);
        flights++; km += d; mo.flights++;
        segsLive.push({ ...s, km: d, airline: name, fare: b.netSpend != null ? segSpend : null });
        al.flights++; al.km += d;
        for (const c of [s.from, s.to]) bump(airports, c, () => ({ code: c, visits: 0 })).visits++;
        const rk = state.view.mergeDir ? [s.from, s.to].sort().join("-") : `${s.from}-${s.to}`;
        const r = bump(routes, rk, () => ({ key: rk, from: rk.split("-")[0], to: rk.split("-")[1], count: 0, km: d, spend: 0, airlines: new Set(), last: "" }));
        r.count++; r.spend += segSpend; r.airlines.add(name); if (s.date > r.last) r.last = s.date;
      }
    }

    // Continuous month axis
    const monthList = [];
    if (list.length) {
      const start = new Date(from + "T00:00:00Z");
      const lastIso = list.reduce((mx, b) => (b.date > mx ? b.date : mx), today);
      const end = new Date((state.view.upcoming ? lastIso : today).slice(0, 7) + "-01T00:00:00Z");
      for (let d = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), 1)); d <= end; d.setUTCMonth(d.getUTCMonth() + 1)) {
        const k = d.toISOString().slice(0, 7);
        monthList.push(months.get(k) || { key: k, spend: 0, flights: 0 });
      }
    }

    return {
      segsLive, conn, list, hidden, flights, km, spend, refunds, priced, pricedFlights, cancelled, upcoming, unpriced,
      airlines: [...airlines.values()], platforms: [...platforms.values()],
      routes: [...routes.values()].sort((a, b) => b.count - a.count || b.km - a.km),
      airports: [...airports.values()], months: monthList,
    };
  }

  // ---------- render ----------
  function render() {
    const d = state.data;
    const hasAny = Object.keys(state.msgs).length > 0;
    $("emptyState").hidden = hasAny && state.all.length > 0;
    if (!hasAny) $("emptyMsg").innerHTML = clientId()
      ? "Press <b>Sync Gmail</b> to pull your flight bookings. Only airline and travel-site emails are read, and everything stays in this browser."
      : "Add your Google OAuth Client ID in <b>Settings</b> (one-time setup), then press <b>Sync Gmail</b>.";
    else if (!state.all.length) $("emptyMsg").textContent = "No flight bookings were recognised in the synced emails. Try a longer period, or add a Gemini key in Settings so unrecognised emails get a second look.";
    $("emptySettingsBtn").hidden = !!clientId() && hasAny;

    renderHero(d);
    renderKPIs(d);
    renderMap(d);
    renderHighlights(d);
    renderStamps(d);
    renderRoutes(d);
    renderDist("airline", d.airlines, state.view.airlineMetric);
    renderDist("platform", d.platforms, state.view.platformMetric);
    renderTimeline(d);
    renderConn(d);
    renderTrips(d);
    renderReview(d);
  }

  function renderKPIs(d) {
    const avg = d.pricedFlights ? d.spend / d.pricedFlights : 0;
    const laps = d.km / 40075;
    const items = [
      { label: "Flights", ico: "✈", v: d.flights, f: fmtNum, sub: d.cancelled ? `${d.cancelled} cancelled booking${d.cancelled > 1 ? "s" : ""} excluded` : `${d.list.length} bookings`, c: "var(--c1)" },
      { label: "Unique routes", ico: "⇄", v: d.routes.length, f: fmtNum, sub: `${d.airports.length} airports`, c: "var(--c2)" },
      { label: "Total spend", ico: "₹", v: d.spend, f: fmtCompactINR, sub: d.refunds ? `after ${fmtINR(d.refunds)} refunds` : d.unpriced ? `${d.unpriced} booking${d.unpriced > 1 ? "s" : ""} without a price` : "net of refunds", c: "var(--c3)" },
      { label: "Avg per flight", ico: "≈", v: avg, f: fmtINR, sub: "per flown segment", c: "var(--c4)" },
      { label: "Distance", ico: "◎", v: d.km, f: (v) => `${fmtNum(v)} km`, sub: laps >= 0.05 ? `${laps.toFixed(2)}× around Earth` : "great-circle", c: "var(--c5)" },
      state.trips.online
        ? { label: "Trips saved", ico: "✦", v: state.trips.list.length, f: fmtNum, sub: nextTrip() ? `next: ${nextTrip().destination} on ${fmtDate(nextTrip().date)}` : "added by the agent (MCP server)", c: "var(--c7)" }
        : { label: "Trips saved", ico: "✦", v: 0, f: fmtNum, sub: "tool server offline (python mcp_server/server.py)", c: "var(--c7)" },
      { label: "Airlines · platforms", ico: "★", v: d.airlines.filter((a) => a.flights).length, f: (v) => `${v} · ${d.platforms.length}`, sub: topName(d.airlines, "flights", "Most flown"), c: "var(--c6)" },
    ];
    $("kpis").innerHTML = items.map((k, i) => `
      <div class="card kpi" style="--kc:${k.c}; animation-delay:${i * 50}ms">
        <div class="kpi-label"><span class="kpi-ico">${k.ico}</span>${k.label}</div>
        <div class="kpi-value" data-v="${k.v}" data-i="${i}">${k.f(0)}</div>
        <div class="kpi-sub">${esc(k.sub)}</div>
      </div>`).join("");
    document.querySelectorAll(".kpi-value").forEach((el) => countUp(el, +el.dataset.v, items[+el.dataset.i].f));
  }
  const topName = (arr, key, pre) => { const t = [...arr].sort((a, b) => b[key] - a[key])[0]; return t && t[key] ? `${pre}: ${t.name}` : "—"; };
  function countUp(el, target, f) {
    const t0 = performance.now(), dur = 900;
    const step = (t) => { const p = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - p, 3); el.textContent = f(target * e); if (p < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }

  // Exact numbers for the year-in-review prompt, so the story never has to do arithmetic.
  function wrappedStats() {
    const d = state.data;
    if (!d) return { period: `last ${state.view.period} months`, flights: 0 };
    const S = d.segsLive;
    const top = (arr, key, n = 3) => [...arr].sort((a, b) => b[key] - a[key]).slice(0, n);
    const longest = S.length ? S.reduce((a, b) => (b.km > a.km ? b : a)) : null;
    const early = S.filter((x) => x.depTime).sort((a, b) => a.depTime.localeCompare(b.depTime))[0];
    const busiest = [...d.months].sort((a, b) => b.flights - a.flights)[0];
    const hours = S.reduce((h, x) => h + x.km / 780 + 0.4, 0);
    const [by, bm] = (busiest?.key || "0-1").split("-");
    return {
      period: `last ${state.view.period} months`,
      traveller_first_name: (state.settings.traveller || "").split(/\s+/)[0] || null,
      flights: d.flights, bookings: d.list.length, cancelled_bookings: d.cancelled,
      km: d.km, times_around_earth: +(d.km / 40075).toFixed(2), est_hours_in_air: Math.round(hours),
      spend_inr: Math.round(d.spend), refunds_inr: Math.round(d.refunds),
      cities: d.airports.map((a) => `${city(a.code)} (${a.code})`),
      home_base: d.airports.length ? city([...d.airports].sort((a, b) => b.visits - a.visits)[0].code) : null,
      top_routes: top(d.routes, "count").map((r) => ({ route: `${r.from}-${r.to}`, flights: r.count })),
      airlines: top(d.airlines.filter((a) => a.flights), "flights", 5).map((a) => ({ name: a.name, flights: a.flights, km: a.km })),
      platforms: top(d.platforms, "bookings", 5).map((p) => ({ name: p.name, bookings: p.bookings, spend_inr: Math.round(p.spend) })),
      busiest_month: busiest && busiest.flights ? { month: `${MON[+bm - 1]} ${by}`, flights: busiest.flights } : null,
      longest_flight: longest ? { route: `${longest.from}-${longest.to}`, km: longest.km, flight: longest.flight, date: longest.date } : null,
      earliest_takeoff: early ? { time: early.depTime, route: `${early.from}-${early.to}`, date: early.date } : null,
      direct_journeys: d.conn.direct.n, connecting_journeys: d.conn.connecting.n,
      layover_airports: [...d.conn.layovers.keys()].map((c) => city(c)),
    };
  }

  // ---- AI call log (short table), kept by the Python server in python/data/calls.jsonl ----
  async function renderCallLog() {
    try {
      const j = await self.FT_BACKEND.calls();
      state.callLog = j;
      $("callLogTable").innerHTML = self.FT_BACKEND.shortHTML(j.summary, "Calls") || `<tbody><tr><td class="muted">No AI calls yet. Ask a question or play your flying year.</td></tr></tbody>`;
    } catch (_) {
      state.callLog = null;
      $("callLogTable").innerHTML = `<tbody><tr><td class="muted">The Python server isn't running, so there's no call log to show. Start it with <code>python python/server.py</code>.</td></tr></tbody>`;
    }
  }

  // ---- hero ----
  function renderHero(d) {
    const box = $("hero");
    box.hidden = !d.flights;
    if (!d.flights) return;
    const first = (state.settings.traveller || "").split(/\s+/)[0];
    const per = state.view.period;
    const laps = d.km / 40075;
    const cities = d.airports.length;
    $("heroEyebrow").textContent = `Your sky story · last ${per} months`;
    $("heroTitle").innerHTML = `${first ? esc(first) + ", you" : "You"} flew <span class="grad">${fmtNum(d.flights)} flights</span> across <span class="grad">${fmtNum(cities)} cities</span>`;
    const hours = d.segsLive.reduce((h, x) => h + x.km / 780 + 0.4, 0);
    const parts = [
      `${fmtNum(d.km)} km in the air${laps >= 0.1 ? ` (${laps.toFixed(2)}× around the Earth)` : ""}`,
      `about ${fmtNum(hours)} hours aloft`,
      d.spend ? `${fmtCompactINR(d.spend)} spent` : "",
    ].filter(Boolean);
    $("heroSub").textContent = parts.join(" · ") + ".";
  }

  // ---- highlights ----
  function renderHighlights(d) {
    const S = d.segsLive;
    if (!S.length) { $("highlights").innerHTML = '<p class="muted">Sync to see your highlights.</p>'; return; }
    const longest = S.reduce((a, b) => (b.km > a.km ? b : a));
    const shortest = S.reduce((a, b) => (b.km < a.km ? b : a));
    const visits = [...d.airports].sort((a, b) => b.visits - a.visits);
    const home = visits[0];
    const dest = visits[1];
    const busiest = [...d.months].sort((a, b) => b.flights - a.flights)[0];
    const early = S.filter((x) => x.depTime).sort((a, b) => a.depTime.localeCompare(b.depTime))[0];
    const late = S.filter((x) => x.depTime).sort((a, b) => b.depTime.localeCompare(a.depTime))[0];
    const priced = S.filter((x) => x.fare);
    const cheap = priced.length ? priced.reduce((a, b) => (b.fare < a.fare ? b : a)) : null;
    const perKm = priced.length ? priced.reduce((a, b) => (b.fare / b.km > a.fare / a.km ? b : a)) : null;
    const [y, m] = (busiest?.key || "0-1").split("-");
    const items = [
      { ico: "🛫", c: "var(--c1)", l: "Longest flight", v: `${longest.from} → ${longest.to}`, s: `${fmtNum(longest.km)} km · ${longest.flight}` },
      { ico: "🏠", c: "var(--c2)", l: "Home base", v: city(home.code), s: `${home.visits} arrivals & departures` },
      { ico: "📍", c: "var(--c3)", l: "Top destination", v: dest ? city(dest.code) : "—", s: dest ? `${dest.visits} visits` : "" },
      { ico: "🗓️", c: "var(--c4)", l: "Busiest month", v: busiest && busiest.flights ? `${MON[+m - 1]} ${y}` : "—", s: busiest ? `${busiest.flights} flights` : "" },
      { ico: "🌅", c: "var(--c5)", l: "Earliest take-off", v: early ? `${early.depTime} · ${early.from} → ${early.to}` : "—", s: early ? fmtDate(early.date) : "" },
      { ico: "🌙", c: "var(--c6)", l: "Latest take-off", v: late ? `${late.depTime} · ${late.from} → ${late.to}` : "—", s: late ? fmtDate(late.date) : "" },
      { ico: "💸", c: "var(--c7)", l: "Cheapest flight", v: cheap ? `${fmtINR(Math.round(cheap.fare))}` : "—", s: cheap ? `${cheap.from} → ${cheap.to} · ${fmtDate(cheap.date)}` : "" },
      { ico: "🪂", c: "var(--c8)", l: "Shortest hop", v: `${shortest.from} → ${shortest.to}`, s: `${fmtNum(shortest.km)} km${perKm ? ` · priciest per km: ${perKm.from}→${perKm.to}` : ""}` },
    ];
    $("highlights").innerHTML = items.map((h) => `<div class="hl"><div class="hl-ico" style="--hc:${h.c}">${h.ico}</div><div><div class="hl-label">${h.l}</div><div class="hl-value">${esc(h.v)}</div><div class="hl-sub">${esc(h.s)}</div></div></div>`).join("");
  }

  // ---- passport stamps ----
  function renderStamps(d) {
    const ap = [...d.airports].sort((a, b) => b.visits - a.visits);
    $("stampsSub").textContent = ap.length ? `${ap.length} cities · hover a stamp` : "Every city you flew in or out of";
    $("stamps").innerHTML = ap.map((a, i) => {
      const rot = ((a.code.charCodeAt(0) * 7 + a.code.charCodeAt(2) * 3) % 21) - 10;
      return `<div class="stamp" style="--sc:${color(i)};--rot:${rot}deg;animation-delay:${i * 60}ms" title="${esc(city(a.code))}: ${a.visits} arrivals & departures"><div><b>${a.code}</b><span>${esc(city(a.code))}</span><i>×${a.visits}</i></div></div>`;
    }).join("") || '<p class="muted">No cities yet.</p>';
  }

  // ---- route map ----
  function el(tag, attrs = {}, parent) {
    const n = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (parent) parent.appendChild(n);
    return n;
  }

  function renderMap(d) {
    const svg = $("map");
    svg.innerHTML = "";
    const W = 900, H = 540;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const used = d.airports.map((a) => ({ ...a, ...AP.airportInfo(a.code) })).filter((a) => a.lat != null);

    // Frame: the whole of India; widen only if you flew abroad.
    const IN = self.FT_INDIA.BOUNDS;
    let { lat0, lat1, lon0, lon1 } = IN;
    if (used.some((a) => a.lat < IN.lat0 || a.lat > IN.lat1 || a.lon < IN.lon0 || a.lon > IN.lon1)) {
      lat0 = Math.min(lat0, ...used.map((a) => a.lat)) - 4; lat1 = Math.max(lat1, ...used.map((a) => a.lat)) + 4;
      lon0 = Math.min(lon0, ...used.map((a) => a.lon)) - 6; lon1 = Math.max(lon1, ...used.map((a) => a.lon)) + 6;
    }
    const k = Math.cos((((lat0 + lat1) / 2) * Math.PI) / 180);
    const gw = (lon1 - lon0) * k, gh = lat1 - lat0;
    const scale = Math.min(W / gw, H / gh);
    const ox = (W - gw * scale) / 2, oy = (H - gh * scale) / 2;
    const proj = (lat, lon) => [ox + (lon - lon0) * k * scale, oy + (lat1 - lat) * scale];
    const poly = (pts) => "M" + pts.map(([lo, la]) => proj(la, lo).map((v) => v.toFixed(1)).join(",")).join(" L") + " Z";

    const defs = el("defs", {}, svg);
    const glow = el("filter", { id: "landGlow", x: "-20%", y: "-20%", width: "140%", height: "140%" }, defs);
    el("feGaussianBlur", { stdDeviation: "6", result: "b" }, glow);
    const fm = el("feMerge", {}, glow); el("feMergeNode", { in: "b" }, fm); el("feMergeNode", { in: "SourceGraphic" }, fm);
    const landGrad = el("linearGradient", { id: "landFill", x1: 0, y1: 0, x2: 1, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": "var(--accent)", "stop-opacity": ".16" }, landGrad);
    el("stop", { offset: "100%", "stop-color": "var(--accent-2)", "stop-opacity": ".10" }, landGrad);

    // graticule
    const step = lon1 - lon0 > 60 ? 15 : 5;
    const g = el("g", {}, svg);
    for (let lo = Math.ceil(lon0 / step) * step; lo <= lon1; lo += step) { const [x] = proj(0, lo); el("line", { x1: x, y1: 0, x2: x, y2: H, class: "graticule" }, g); }
    for (let la = Math.ceil(lat0 / step) * step; la <= lat1; la += step) { const [, y] = proj(la, 0); el("line", { x1: 0, y1: y, x2: W, y2: y, class: "graticule" }, g); }

    // India
    const IND = self.FT_INDIA;
    el("path", { d: poly(IND.SRI_LANKA), class: "land-neighbour" }, g);
    el("path", { d: poly(IND.MAINLAND), class: "land-shadow", filter: "url(#landGlow)" }, g);
    el("path", { d: poly(IND.MAINLAND), class: "land", fill: "url(#landFill)" }, g);
    for (const isl of IND.ISLANDS) el("path", { d: poly(isl), class: "land", fill: "url(#landFill)" }, g);
    for (const st of IND.STATES) {
      const sp = el("path", { d: poly(st.pts), class: "state-line" }, g);
      const nm = st.name;
      sp.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(nm)}</b>`));
      sp.addEventListener("mouseleave", hideTip);
    }
    el("path", { d: poly(IND.MAINLAND), class: "land-edge" }, g);
    for (const [lo, la] of IND.DOTS) { const [x, y] = proj(la, lo); el("circle", { cx: x, cy: y, r: 1.4, class: "land-dot" }, g); }

    // other airports, faint, for orientation
    for (const [code, r] of Object.entries(AP.AIRPORTS)) {
      if (r[1] < lat0 || r[1] > lat1 || r[2] < lon0 || r[2] > lon1) continue;
      if (used.some((a) => a.code === code)) continue;
      const [x, y] = proj(r[1], r[2]);
      const dot = el("circle", { cx: x, cy: y, r: 1.8, class: "ref-dot" }, g);
      dot.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(r[0])} (${code})</b><span class="muted">not flown in this period</span>`));
      dot.addEventListener("mouseleave", hideTip);
    }

    if (!used.length) {
      const t = el("text", { x: W / 2, y: H / 2, "text-anchor": "middle", class: "map-empty" }, svg);
      t.textContent = "Your routes will appear here after syncing";
      $("mapSub").textContent = "Every route you flew";
      return;
    }

    // arcs (undirected for drawing)
    const pairs = new Map();
    for (const r of d.routes) {
      const key = [r.from, r.to].sort().join("-");
      const p = pairs.get(key) || { a: key.split("-")[0], b: key.split("-")[1], count: 0, dirs: [] };
      p.count += r.count; p.dirs.push(r); pairs.set(key, p);
    }
    const max = Math.max(...[...pairs.values()].map((p) => p.count));
    const arcs = el("g", {}, svg);
    const tops = []; let i = 0;
    for (const p of pairs.values()) {
      const A = AP.airportInfo(p.a), B = AP.airportInfo(p.b);
      if (A.lat == null || B.lat == null) continue;
      const [x1, y1] = proj(A.lat, A.lon), [x2, y2] = proj(B.lat, B.lon);
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy);
      const bend = Math.min(0.3 * len, 140);
      const cx = mx - (dy / len) * bend, cy = my + (dx / len) * bend;
      const dPath = `M${x1},${y1} Q${cx},${cy} ${x2},${y2}`;
      const gid = `ag${i++}`;
      const lg = el("linearGradient", { id: gid, gradientUnits: "userSpaceOnUse", x1, y1, x2, y2 }, defs);
      el("stop", { offset: "0%", "stop-color": "var(--accent)" }, lg);
      el("stop", { offset: "100%", "stop-color": "var(--accent-2)" }, lg);
      const w = 1.6 + 4 * Math.sqrt(p.count / max);
      const arc = el("path", { d: dPath, class: "arc", stroke: `url(#${gid})`, "stroke-width": w }, arcs);
      const arcLen = arc.getTotalLength ? Math.ceil(arc.getTotalLength()) + 2 : 2000;
      arc.style.setProperty("--len", arcLen);
      arc.style.animationDelay = `${(i * 0.12).toFixed(2)}s`;
      el("path", { d: dPath, class: "arc-flow", "stroke-width": Math.max(1, w / 2.2) }, arcs);
      const hit = el("path", { d: dPath, class: "arc-hit" }, arcs);
      const tip = p.dirs.map((r) => `${r.from} → ${r.to}: <b style="display:inline">${r.count}</b> flight${r.count > 1 ? "s" : ""}`).join("<br>");
      hit.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(city(p.a))} ⇄ ${esc(city(p.b))}</b>${tip}<br><span class="muted">${fmtNum(p.dirs[0].km)} km</span>`));
      hit.addEventListener("mouseleave", hideTip);
      tops.push({ count: p.count, d: dPath });
    }
    // planes along the three busiest routes
    tops.sort((a, b) => b.count - a.count).slice(0, 3).forEach((t, k) => {
      const pg = el("g", {}, svg);
      el("path", { class: "plane", d: "M8 0 L-6 -6 L-3 0 L-6 6 Z" }, pg);
      const am = el("animateMotion", { dur: `${6 + k * 1.5}s`, begin: `${1.6 + k}s`, repeatCount: "indefinite", rotate: "auto", path: t.d, keyPoints: k % 2 ? "1;0" : "0;1", keyTimes: "0;1", calcMode: "linear" }, pg);
      am.beginElement?.();
    });
    // airports
    const maxV = Math.max(...used.map((a) => a.visits));
    const apg = el("g", {}, svg);
    for (const a of used.sort((x, y) => y.visits - x.visits)) {
      const [x, y] = proj(a.lat, a.lon);
      const r = 3.5 + 4 * Math.sqrt(a.visits / maxV);
      el("circle", { cx: x, cy: y, r, class: "ap-pulse", style: `animation-delay:${(Math.random() * 2).toFixed(2)}s` }, apg);
      const dot = el("circle", { cx: x, cy: y, r, class: "ap-dot" }, apg);
      dot.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(a.city)} (${a.code})</b>${a.visits} arrivals + departures`));
      dot.addEventListener("mouseleave", hideTip);
      const lbl = el("text", { x: x + r + 5, y: y + 4, class: "ap-label" }, apg); lbl.textContent = a.code;
      const sub = el("text", { x: x + r + 5, y: y + 16, class: "ap-city" }, apg); sub.textContent = a.city;
    }
    $("mapSub").textContent = `${pairs.size} city pair${pairs.size > 1 ? "s" : ""} · ${used.length} airports · busiest line glows thickest`;
  }

  // ---- routes list ----
  function renderRoutes(d) {
    const max = d.routes[0]?.count || 1;
    const arrow = state.view.mergeDir ? "⇄" : "→";
    $("routesSub").textContent = d.routes.length ? `${d.routes.length} unique route${d.routes.length > 1 ? "s" : ""}, ranked by flights` : "No flights in this period";
    $("routeList").innerHTML = d.routes.map((r, i) => `
      <div class="route">
        <div class="route-rank">${i + 1}</div>
        <div class="route-main">
          <div class="route-codes">${r.from}<span class="arrow">${arrow}</span>${r.to}</div>
          <div class="route-cities">${esc(city(r.from))} ${arrow} ${esc(city(r.to))} · ${[...r.airlines].map(esc).join(", ")} · ${fmtNum(r.km)} km</div>
          <div class="route-bar"><i style="width:${(r.count / max) * 100}%"></i></div>
        </div>
        <div class="route-count"><b>${r.count}</b><span>flight${r.count > 1 ? "s" : ""}</span></div>
      </div>`).join("") || `<p class="muted">Nothing to show yet.</p>`;
  }

  // ---- donut + table ----
  function renderDist(kind, rows, metric) {
    const svg = $(`${kind}Donut`), table = $(`${kind}Table`);
    const val = (r) => (metric === "spend" ? r.spend : metric === "km" ? r.km : metric === "bookings" ? r.bookings : r.flights);
    let data = rows.filter((r) => val(r) > 0).sort((a, b) => val(b) - val(a));
    if (data.length > 7) {
      const rest = data.slice(6);
      const other = { name: `Others (${rest.length})`, flights: 0, spend: 0, km: 0, bookings: 0, priced: 0 };
      for (const r of rest) for (const k of ["flights", "spend", "km", "bookings", "priced"]) other[k] += r[k] || 0;
      data = [...data.slice(0, 6), other];
    }
    const total = data.reduce((s, r) => s + val(r), 0);
    svg.innerHTML = "";
    const cx = 110, cy = 110, R = 96, r0 = 64;
    if (!total) {
      el("circle", { cx, cy, r: (R + r0) / 2, fill: "none", stroke: "var(--grid)", "stroke-width": R - r0 }, svg);
    } else {
      let a0 = -Math.PI / 2;
      data.forEach((row, i) => {
        const frac = val(row) / total;
        const a1 = a0 + frac * Math.PI * 2 - (data.length > 1 ? 0.025 : 0);
        const path = el("path", { d: arcPath(cx, cy, R, r0, a0, Math.max(a0 + 0.001, a1)), fill: color(i) }, svg);
        path.addEventListener("mousemove", (e) => showTip(e, `<b>${esc(row.name)}</b>${fmtMetric(metric, val(row))} · ${(frac * 100).toFixed(1)}%`));
        path.addEventListener("mouseleave", hideTip);
        a0 += frac * Math.PI * 2;
      });
    }
    const t1 = el("text", { x: cx, y: cy + 2, class: "center-v" }, svg); t1.textContent = metric === "spend" ? fmtCompactINR(total) : metric === "km" ? `${fmtNum(total / 1000)}k` : fmtNum(total);
    const t2 = el("text", { x: cx, y: cy + 20, class: "center-l" }, svg); t2.textContent = metric === "km" ? "km flown" : metric;

    const isAir = kind === "airline";
    table.innerHTML = `<table>
      <thead><tr><th>${isAir ? "Airline" : "Platform"}</th><th class="num">${isAir ? "Flights" : "Bookings"}</th><th class="num">Spend</th><th class="num">Avg</th>${isAir ? '<th class="num">Km</th>' : ""}<th class="num">Share</th></tr></thead>
      <tbody>${data.map((r, i) => {
        const share = total ? (val(r) / total) * 100 : 0;
        const n = isAir ? r.flights : r.bookings;
        const avg = r.priced ? r.spend / (isAir ? r.priced : r.priced) : null;
        return `<tr>
          <td><span class="sw" style="background:${color(i)}"></span>${esc(r.name)}</td>
          <td class="num">${fmtNum(n)}</td>
          <td class="num">${fmtINR(Math.round(r.spend))}</td>
          <td class="num">${avg ? fmtINR(Math.round(avg)) : "—"}</td>
          ${isAir ? `<td class="num">${fmtNum(r.km)}</td>` : ""}
          <td class="num">${share.toFixed(0)}%<span class="share-bar"><i style="width:${share}%;background:${color(i)}"></i></span></td>
        </tr>`;
      }).join("") || `<tr><td colspan="6" class="muted">No data</td></tr>`}</tbody></table>
      ${isAir ? '<p class="hint">Avg = average fare per flight segment. A booking\'s fare is split evenly across its segments.</p>' : '<p class="hint">Avg = average paid per booking.</p>'}`;
  }
  const fmtMetric = (m, v) => (m === "spend" ? fmtINR(Math.round(v)) : m === "km" ? `${fmtNum(v)} km` : `${fmtNum(v)} ${m}`);
  function arcPath(cx, cy, R, r, a0, a1) {
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const p = (rad, a) => `${cx + rad * Math.cos(a)},${cy + rad * Math.sin(a)}`;
    return `M${p(R, a0)} A${R},${R} 0 ${large} 1 ${p(R, a1)} L${p(r, a1)} A${r},${r} 0 ${large} 0 ${p(r, a0)} Z`;
  }

  // ---- timeline ----
  function renderTimeline(d) {
    const svg = $("timeline");
    svg.innerHTML = "";
    const W = Math.max(600, svg.clientWidth || 1000), H = 260, L = 64, R = 40, T = 16, B = 34;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const ms = monthsWithTrips(d.months);
    if (!ms.length) { const t = el("text", { x: W / 2, y: H / 2, "text-anchor": "middle", class: "tl-axis" }, svg); t.textContent = "No data for this period"; return; }
    const maxS = Math.max(1, ...ms.map((m) => m.spend)), maxF = Math.max(1, ...ms.map((m) => m.flights));
    const niceS = niceMax(maxS), niceF = Math.max(2, Math.ceil(maxF));
    const bw = (W - L - R) / ms.length;
    const y = (v) => T + (H - T - B) * (1 - v / niceS);
    const yF = (v) => T + (H - T - B) * (1 - v / niceF);
    const defs = el("defs", {}, svg);
    const lg = el("linearGradient", { id: "tlg", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": "var(--accent)" }, lg);
    el("stop", { offset: "100%", "stop-color": "var(--accent-2)", "stop-opacity": ".55" }, lg);
    for (let i = 0; i <= 4; i++) {
      const v = (niceS * i) / 4, yy = y(v);
      el("line", { x1: L, x2: W - R, y1: yy, y2: yy, class: "tl-grid" }, svg);
      const t = el("text", { x: L - 8, y: yy + 4, "text-anchor": "end", class: "tl-axis" }, svg); t.textContent = fmtCompactINR(v);
      const tf = el("text", { x: W - R + 8, y: yF((niceF * i) / 4) + 4, class: "tl-axis" }, svg); tf.textContent = +((niceF * i) / 4).toFixed(1);
    }
    const pts = [];
    ms.forEach((m, i) => {
      const x = L + i * bw;
      const h = H - B - y(m.spend);
      const rect = el("rect", { x: x + bw * 0.18, y: y(m.spend), width: bw * 0.64, height: Math.max(0, h), rx: Math.min(6, bw * 0.2), fill: "url(#tlg)", class: "tl-bar" }, svg);
      const [yy, mm] = m.key.split("-");
      rect.addEventListener("mousemove", (e) => showTip(e, `<b>${MON[+mm - 1]} ${yy}</b>${fmtINR(Math.round(m.spend))} · ${m.flights} flight${m.flights === 1 ? "" : "s"}`));
      rect.addEventListener("mouseleave", hideTip);
      if (ms.length <= 18 || i % Math.ceil(ms.length / 18) === 0) {
        const t = el("text", { x: x + bw / 2, y: H - 12, "text-anchor": "middle", class: "tl-axis" }, svg);
        t.textContent = `${MON[+mm - 1]} '${yy.slice(2)}`;
      }
      pts.push([x + bw / 2, yF(m.flights)]);
      // saved trips in this month: an amber diamond with the count, hover for the list
      const here = state.trips.list.filter((t) => t.date.startsWith(m.key));
      if (here.length) {
        const cx = x + bw / 2, cy = T + 10;
        const g = el("g", { class: "tl-trip" }, svg);
        el("path", { d: `M${cx},${cy - 9} L${cx + 9},${cy} L${cx},${cy + 9} L${cx - 9},${cy} Z` }, g);
        const n = el("text", { x: cx, y: cy + 4, "text-anchor": "middle" }, g); n.textContent = here.length;
        g.addEventListener("mousemove", (e) => showTip(e, `<b>Saved trips · ${MON[+mm - 1]} ${yy}</b>${here.map((t) => `${esc(t.title)} (${esc(t.date)})`).join("<br>")}`));
        g.addEventListener("mouseleave", hideTip);
      }
    });
    el("path", { d: "M" + pts.map((p) => p.join(",")).join(" L"), class: "tl-line" }, svg);
    pts.forEach(([x, yy], i) => { if (ms[i].flights) el("circle", { cx: x, cy: yy, r: 4, class: "tl-dot" }, svg); });
  }
  function niceMax(v) { const p = Math.pow(10, Math.floor(Math.log10(v))); for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p; return 10 * p; }

  // ---- direct vs connecting ----
  function renderConn(d) {
    const c = d.conn, total = c.direct.n + c.connecting.n;
    const pct = (n) => (total ? (n / total) * 100 : 0);
    const avg = (b) => (b.priced ? fmtINR(Math.round(b.spend / b.priced)) : "—");
    const lay = [...c.layovers.entries()].sort((a, b) => b[1] - a[1]);
    $("connBox").innerHTML = `
      <div class="conn-stats">
        <div class="conn-stat"><div class="lbl"><span class="sw" style="background:var(--c2)"></span>Direct</div>
          <div class="val">${c.direct.n}</div><div class="sub">journeys · avg ${avg(c.direct)}</div></div>
        <div class="conn-stat"><div class="lbl"><span class="sw" style="background:var(--c3)"></span>Connecting</div>
          <div class="val">${c.connecting.n}</div><div class="sub">journeys · avg ${avg(c.connecting)}</div></div>
      </div>
      <div class="conn-bar"><i style="width:${pct(c.direct.n)}%;background:var(--c2)"></i><i style="width:${pct(c.connecting.n)}%;background:var(--c3)"></i></div>
      <div class="conn-legend"><span>${pct(c.direct.n).toFixed(0)}% direct</span><span>${pct(c.connecting.n).toFixed(0)}% connecting</span></div>
      ${lay.length ? `<p class="hint" style="margin-top:12px">Layover airports: ${lay.map(([a, n]) => `<b>${a}</b> ${esc(city(a))} (${n})`).join(", ")}</p>` : ""}
      <div class="conn-list">${c.trips.sort((a, b) => b.date.localeCompare(a.date)).map((t) => `
        <div class="conn-item"><span><b>${t.from} → ${t.to}</b> <span class="via">via ${t.via.join(", ")}</span></span><span class="muted">${fmtDate(t.date)} · ${esc(t.flights.join(" + "))}</span></div>`).join("")}</div>
      ${total ? "" : '<p class="muted">No journeys in this period.</p>'}`;
  }

  // ---- trips table ----
  function routeLabel(b) {
    const s = b.segments;
    if (s.length === 1) return { main: `${s[0].from} → ${s[0].to}`, sub: `${city(s[0].from)} → ${city(s[0].to)}` };
    const chain = [s[0].from];
    let contiguous = true;
    for (const x of s) { if (x.from !== chain[chain.length - 1]) contiguous = false; chain.push(x.to); }
    if (s.length === 2 && s[0].from === s[1].to && s[0].to === s[1].from) return { main: `${s[0].from} ⇄ ${s[0].to}`, sub: "Round trip" };
    if (contiguous) return { main: `${chain[0]} → ${chain[chain.length - 1]}`, sub: `via ${chain.slice(1, -1).join(", ")}` };
    return { main: s.map((x) => `${x.from}→${x.to}`).join(", "), sub: `${s.length} segments` };
  }

  function filteredTrips(d) {
    const q = state.view.search.trim().toLowerCase();
    let rows = d.list;
    if (q) rows = rows.filter((b) => [b.pnr, b.platform, b.airline, ...b.bookingIds, ...b.segments.flatMap((s) => [s.from, s.to, city(s.from), city(s.to), s.flight])].join(" ").toLowerCase().includes(q));
    const { key, dir } = state.view.sort;
    return [...rows].sort((a, b) => {
      const va = a[key] ?? -1, vb = b[key] ?? -1;
      return (va > vb ? 1 : va < vb ? -1 : 0) * dir;
    });
  }

  function renderTrips(d) {
    const today = todayIso();
    const rows = filteredTrips(d);
    $("tripsSub").textContent = `${rows.length} booking${rows.length === 1 ? "" : "s"} · click a column to sort`;
    const acct = encodeURIComponent(account());
    $("tripRows").innerHTML = rows.map((b) => {
      const rl = routeLabel(b);
      const st = b.status === "cancelled" ? '<span class="chip bad">Cancelled</span>' : b.date > today ? '<span class="chip up">Upcoming</span>' : '<span class="chip ok">Flown</span>';
      const paid = b.netSpend == null ? '<span class="muted">—</span>' : b.refund ? `<span title="Paid ${fmtINR(b.price)}, refunded ${fmtINR(b.refund)}">${fmtINR(b.netSpend)}</span>` : fmtINR(b.netSpend);
      return `<tr class="${b.status === "cancelled" ? "strike-row" : ""}">
        <td>${fmtDate(b.date)}</td>
        <td class="route-cell"><b>${esc(rl.main)}</b><div class="via">${esc(rl.sub)}</div></td>
        <td>${esc(b.segments.map((s) => s.flight).join(", "))}</td>
        <td>${esc(b.airline)}</td>
        <td>${esc(b.platform)}${b.inferred ? ' <span class="chip warn" title="No booking confirmation found; detected from airline check-in/seat emails">inferred</span>' : ""}</td>
        <td><code>${esc(b.pnr || "—")}</code></td>
        <td class="num">${paid}</td>
        <td>${st}</td>
        <td><div class="row-actions">
          <a href="https://mail.google.com/mail/?authuser=${acct}#all/${b.primaryMessageId}" target="_blank" rel="noopener" title="Open email">✉</a>
          <button data-hide="${esc(b.key)}" title="Hide this booking (e.g. booked for someone else)">✕</button>
        </div></td>
      </tr>`;
    }).join("") || `<tr><td colspan="9" class="muted" style="text-align:center;padding:24px">No bookings in this period</td></tr>`;
  }

  function renderReview(d) {
    const { from } = periodBounds();
    const fromMs = Date.parse(from) - 60 * 864e5;
    const un = state.unparsed.filter((u) => u.date >= fromMs);
    const acct = encodeURIComponent(account());
    $("reviewBox").hidden = !un.length;
    $("reviewSummary").textContent = `${un.length} booking-like email${un.length === 1 ? "" : "s"} couldn't be read automatically${state.settings.aiRead ? (state.health ? " even with AI" : " (start the Python server to let AI read them)") : " (turn on AI reading in Settings)"}`;
    $("reviewList").innerHTML = un.map((u) => `<div class="review-item"><span>${esc(u.subject)}<br><span class="muted">${esc(u.from)} · ${new Date(u.date).toLocaleDateString()}</span></span><a href="https://mail.google.com/mail/?authuser=${acct}#all/${u.id}" target="_blank" rel="noopener">Open</a></div>`).join("");
    const { from: pf, to: pt } = periodBounds();
    const others = state.others.filter((b) => b.date >= pf && b.date <= pt);
    if (others.length) {
      $("reviewBox").hidden = false;
      $("reviewSummary").textContent = [un.length ? `${un.length} unreadable email${un.length === 1 ? "" : "s"}` : "", `${others.length} booking${others.length === 1 ? "" : "s"} for other travellers (not counted)`].filter(Boolean).join(" · ");
      $("reviewList").innerHTML += others.map((b) => `<div class="review-item"><span>${fmtDate(b.date)} · ${esc(routeLabel(b).main)} · ${esc(b.airline)} · ${esc(b.platform)} · ${fmtINR(b.netSpend)}<br><span class="muted">"${esc(state.settings.traveller)}" not found among passengers</span></span><a href="https://mail.google.com/mail/?authuser=${acct}#all/${b.primaryMessageId}" target="_blank" rel="noopener">Open</a></div>`).join("");
    }
    $("hiddenBox").hidden = !d.hidden.length;
    $("hiddenSummary").textContent = `${d.hidden.length} hidden booking${d.hidden.length === 1 ? "" : "s"}`;
    $("hiddenList").innerHTML = d.hidden.map((b) => `<div class="review-item"><span>${fmtDate(b.date)} · ${esc(routeLabel(b).main)} · ${esc(b.airline)} · ${esc(b.pnr || "")}</span><button class="btn ghost small" data-unhide="${esc(b.key)}">Restore</button></div>`).join("");
  }

  // ---------- CSV ----------
  function exportCSV() {
    const rows = filteredTrips(state.data);
    const head = ["Date", "From", "To", "Via", "Flights", "Airline", "Platform", "PNR", "Booking IDs", "Price (INR)", "Refund (INR)", "Net (INR)", "Status", "Distance (km)"];
    const lines = rows.map((b) => {
      const s = b.segments, chain = s.map((x) => x.from).concat(s[s.length - 1].to);
      return [b.date, s[0].from, s[s.length - 1].to, chain.slice(1, -1).join(" "), s.map((x) => x.flight).join(" "), b.airline, b.platform, b.pnr || "", b.bookingIds.join(" "), b.price ?? "", b.refund || "", b.netSpend ?? "", b.status, s.reduce((t, x) => t + AP.haversineKm(x.from, x.to), 0)];
    });
    const csv = [head, ...lines].map((r) => r.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = `flights-last-${state.view.period}-months.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  // ---------- tooltip ----------
  const tipEl = $("tooltip");
  function showTip(e, html) {
    tipEl.innerHTML = html; tipEl.style.opacity = 1;
    const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + w > innerWidth - 8) x = e.clientX - w - 14;
    if (y + h > innerHeight - 8) y = e.clientY - h - 14;
    tipEl.style.left = `${x}px`; tipEl.style.top = `${y}px`;
  }
  const hideTip = () => (tipEl.style.opacity = 0);

  // ---------- settings drawer ----------
  function openDrawer() {
    $("emailInput").value = state.settings.email || "";
    $("travellerInput").value = state.settings.traveller ?? "";
    $("clientIdInput").value = state.settings.clientId || "";
    $("clientIdInput").placeholder = state.envInfo.env.GOOGLE_OAUTH_CLIENT_ID ? "Using GOOGLE_OAUTH_CLIENT_ID from .env" : "xxxxxxxx.apps.googleusercontent.com";
    $("providerSel").value = currentProvider();
    $("aiReadChk").checked = !!state.settings.aiRead;
    renderServerStatus();
    pingServer();
    $("redirectUri").textContent = G.redirectUrl();
    $("drawer").classList.add("open"); $("drawerBackdrop").hidden = false;
  }
  function closeDrawer() { $("drawer").classList.remove("open"); $("drawerBackdrop").hidden = true; }

  // ---------- theme ----------
  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    $("themeSel").value = t;
    try { localStorage.setItem("ft_theme", t); } catch (_) {}
  }

  // ---------- wire up ----------
  function bind() {
    $("syncBtn").onclick = sync;
    $("settingsBtn").onclick = openDrawer;
    $("emptySettingsBtn").onclick = openDrawer;
    $("closeDrawer").onclick = closeDrawer;
    $("drawerBackdrop").onclick = closeDrawer;
    $("copyRedirect").onclick = () => navigator.clipboard.writeText(G.redirectUrl());
    $("saveSettings").onclick = async () => {
      const prevClient = state.settings.clientId;
      state.settings = {
        email: $("emailInput").value.trim(),
        traveller: $("travellerInput").value.trim(),
        clientId: $("clientIdInput").value.trim(),
        provider: $("providerSel").value,
        aiRead: $("aiReadChk").checked,
      };
      await refreshEnv();
      self.FT_ASK.setProvider(state.settings.provider);
      await chrome.storage.local.set({ ft_settings: state.settings });
      if (prevClient !== state.settings.clientId) await chrome.storage.local.remove("ft_token");
      closeDrawer(); recompute();
      status("Settings saved. Press Sync Gmail to fetch your flights.", 100);
      setTimeout(() => status(null), 3000);
    };
    $("signOutBtn").onclick = async () => { await G.signOut(); $("accountLabel").textContent = "Signed out"; closeDrawer(); };
    $("clearBtn").onclick = async () => {
      if (!confirm("Delete all cached emails and parsed flights from this browser? Your Gmail is not touched.")) return;
      await chrome.storage.local.remove(["ft_msgs", "ft_synced", "ft_excluded"]);
      state.msgs = {}; state.synced = null; state.excluded = [];
      closeDrawer(); recompute();
    };

    $("periodSel").onchange = async (e) => {
      state.view.period = +e.target.value; await saveView();
      state.data = aggregate(); render();
      if (clientId() && (!state.synced || state.synced.months < state.view.period)) sync();
    };
    $("themeSel").onchange = async (e) => { state.view.theme = e.target.value; applyTheme(state.view.theme); await saveView(); renderMap(state.data); };
    $("upcomingChk").onchange = async (e) => { state.view.upcoming = e.target.checked; await saveView(); state.data = aggregate(); render(); };
    $("mergeDirChk").onchange = async (e) => { state.view.mergeDir = e.target.checked; await saveView(); state.data = aggregate(); render(); };

    for (const [id, key] of [["airlineMetric", "airlineMetric"], ["platformMetric", "platformMetric"]]) {
      $(id).addEventListener("click", async (e) => {
        const b = e.target.closest("button"); if (!b) return;
        state.view[key] = b.dataset.v;
        $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        await saveView();
        if (key === "airlineMetric") renderDist("airline", state.data.airlines, b.dataset.v);
        else renderDist("platform", state.data.platforms, b.dataset.v);
      });
    }

    document.querySelectorAll("th[data-sort]").forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.sort, s = state.view.sort;
      state.view.sort = { key: k, dir: s.key === k ? -s.dir : k === "date" || k === "netSpend" ? -1 : 1 };
      renderTrips(state.data);
    }));
    $("searchBox").addEventListener("input", (e) => { state.view.search = e.target.value; renderTrips(state.data); });
    $("csvBtn").onclick = exportCSV;

    document.addEventListener("click", async (e) => {
      const h = e.target.closest("[data-hide]"), u = e.target.closest("[data-unhide]");
      if (h) state.excluded = [...new Set([...state.excluded, h.dataset.hide])];
      else if (u) state.excluded = state.excluded.filter((k) => k !== u.dataset.unhide);
      else return;
      await chrome.storage.local.set({ ft_excluded: state.excluded });
      state.data = aggregate(); render();
    });

    let rt;
    addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => renderTimeline(state.data), 150); });
  }

  async function init() {
    try { const t = localStorage.getItem("ft_theme"); if (t) document.documentElement.dataset.theme = t; } catch (_) {}
    await load();
    applyTheme(state.view.theme);
    $("periodSel").value = String(state.view.period);
    $("upcomingChk").checked = state.view.upcoming;
    $("mergeDirChk").checked = state.view.mergeDir;
    $("airlineMetric").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === state.view.airlineMetric));
    $("platformMetric").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === state.view.platformMetric));
    await refreshEnv(); // also points FT_BACKEND at WINGSPAN_SERVER
    pingServer();
    if (state.synced) $("accountLabel").textContent = `${account()} · synced ${new Date(state.synced.at).toLocaleString()}`;
    bind();
    recompute();
    // "Your flying year": streamed story over the same bookings plus exact stats
    self.FT_WRAPPED.mount({
      onCallLogged: renderCallLog,
      getProvider: () => currentProvider(),
      getBookings: () => self.FT_SHAPE.compactBookings(state.data ? state.data.list : [], AP.haversineKm),
      getStats: wrappedStats,
      modelFor,
    });
    // The Agent page runs in its own tab, so hand it the bookings currently on screen (same compact shape Ask uses).
    const agentBtn = document.getElementById("agentBtn");
    if (agentBtn) agentBtn.addEventListener("click", async (e) => {
      e.preventDefault();
      try { await chrome.storage.local.set({ ft_agent_bookings: self.FT_SHAPE.compactBookings(state.data ? state.data.list : [], AP.haversineKm) }); } catch (_) {}
      location.href = "agent.html";
    });
    // Ask Wingspan: the bookings currently on screen (period + filters), compacted for the prompt
    self.FT_ASK.mount({
      provider: currentProvider(),
      getBookings: () => self.FT_SHAPE.compactBookings(state.data ? state.data.list : [], AP.haversineKm),
      modelFor,
      onServerDown: () => { state.health = null; renderServerStatus(); },
      onProviderChange: async (p) => { state.settings.provider = p; await chrome.storage.local.set({ ft_settings: state.settings }); },
      onCallLogged: renderCallLog,
    });
    $("callLogClear").onclick = async () => {
      if (!confirm("Clear the AI call log (on the Python server) and all replay recordings?")) return;
      try { await self.FT_BACKEND.clearCalls(); } catch (_) {}
      await self.FT_TRACE.clear(); renderCallLog(); self.FT_ASK.refreshTraces();
    };
    $("callLogCopy").onclick = async () => { const j = state.callLog || (await self.FT_BACKEND.calls()); navigator.clipboard.writeText(j.short_markdown); };
    renderCallLog();
    // saved trips: load now, and again when this tab is shown (the agent may have added one meanwhile) and every 30 s
    loadTrips();
    document.addEventListener("visibilitychange", () => { if (!document.hidden) loadTrips(); });
    window.addEventListener("focus", loadTrips);
    setInterval(() => { if (!document.hidden) loadTrips(); }, 30000);
  }

  init();
})();
