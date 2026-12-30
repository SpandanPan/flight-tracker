// Agent page. The agent itself runs in Python (python/wingspan/agent.py, served by POST /ai/agent). It calls
// the LLM in a loop: LLM -> tool call -> tool result -> LLM -> ... -> final answer. This page only DRAWS what
// the server streams: one card per step (thought, tool call, tool result, guardrail rejections) and, on the
// right, the growing `messages` list the model receives on every call (the agent's memory).
//
// Every run is recorded (the events with their timing) and can be replayed at 1x-8x with no model call.
(() => {
  const $ = (id) => document.getElementById(id);
  const B = self.FT_BACKEND;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const KEY = "ft_agent_runs", MAX_RUNS = 8;
  const QUESTIONS = [
    "What is my total spend, and how much CO2 did my IndiGo flights cause?",
    "Which airline did I fly the most kilometres with, and what did I spend per km on it?",
    "How much did I spend through Yatra, and what share of my total spend is that?",
    "How far is BLR to LHR, and how much CO2 would one passenger cause?",
    "Email me my total spend and the CO2 of my IndiGo flights.",
    "Find the weather at CCU for 2026-12-30.",
    "Add a trip to CCU on 2026-12-30.",
    "List my saved trips.",
    "Delete trip t1.",
    "Convert 250 km to miles, and tell me what weekday 2026-12-30 is.",
    "Find the weather at CCU for my next trip, save it in my trip notes, and show it on a dashboard.",
    "Find the weather at CCU for my next trip, save it in my trip notes, show it on a dashboard, and email me the summary.",
    "Add a trip to DEL on 2027-02-14 and show it on the dashboard.",
    "Design me a custom UI for my trips: a bar chart of the rain chance for my next trip's airport, plus my trip notes.",
  ];

  let running = false, controller = null, replayTimer = null, rec = [], t0 = 0, health = null, bookings = null;
  let steps = {}, calls = 0, prevMsgCount = 0, current = null, lastSent = 0;

  try { const t = localStorage.getItem("ft_theme"); if (t) document.documentElement.dataset.theme = t; } catch (_) {}

  // ---------- recordings ----------
  async function listRuns() { try { return (await chrome.storage.local.get(KEY))[KEY] || []; } catch (_) { return []; } }
  async function saveRun(run) {
    try { const all = await listRuns(); all.unshift(run); await chrome.storage.local.set({ [KEY]: all.slice(0, MAX_RUNS) }); await fillRuns(run.id); } catch (_) {}
  }
  async function fillRuns(selectId) {
    const runs = await listRuns();
    $("runSel").innerHTML = runs.length
      ? runs.map((r) => `<option value="${esc(r.id)}">${esc(r.label)}</option>`).join("")
      : `<option value="">No recordings yet</option>`;
    if (selectId) $("runSel").value = selectId;
    $("replayBtn").disabled = !runs.length || running;
  }

  // ---------- drawing ----------
  function resetView() {
    steps = {}; calls = 0; prevMsgCount = 0; current = null; lastSent = 0;
    $("chain").innerHTML = ""; $("mem").innerHTML = ""; $("totals").innerHTML = ""; $("meter").hidden = true;
    $("memSub").textContent = "The list the model receives on the next call.";
  }

  // One message in the memory list. `tag` says where it came from, e.g. "reply of step 2" or "tool result".
  function msgHTML(m, i, isNew, tag) {
    const txt = typeof m.content === "string" ? m.content : JSON.stringify(m.content);
    return `<div class="m-msg${isNew ? " new" : ""}" data-i="${i}"><span class="m-role ${esc(m.role)}">${esc(m.role)}</span><span class="muted">#${i + 1}${tag ? " · " + esc(tag) : ""}</span><span class="m-txt">${esc(txt)}</span></div>`;
  }
  const memNote = (extra) => { $("memSub").textContent = `${prevMsgCount} message${prevMsgCount === 1 ? "" : "s"} so far. ${extra} Click one to expand.`; };

  // At the start of each LLM call the server sends the whole list it is about to send (the truth).
  function drawMemory(messages) {
    $("mem").innerHTML = messages.map((m, i) => msgHTML(m, i, i >= prevMsgCount, "")).join("");
    prevMsgCount = messages.length;
    memNote(`All ${messages.length} are sent to the LLM on step ${calls}.`);
  }
  // Between calls, new messages are appended the moment they exist: the model's reply, then the tool result.
  function appendMemory(added, tag) {
    for (const m of added || []) {
      $("mem").insertAdjacentHTML("beforeend", msgHTML(m, prevMsgCount, true, tag));
      prevMsgCount++;
    }
    const last = $("mem").lastElementChild; if (last) last.scrollIntoView({ block: "nearest", behavior: "smooth" });
    memNote("The next call will send all of them.");
  }

  // The history this call carries: every message so far, oldest first. Messages added since the previous call are marked NEW.
  function histHTML(messages, from) {
    const rows = messages.map((m, i) => {
      const t = typeof m.content === "string" ? m.content : JSON.stringify(m.content);
      const fresh = i >= from;
      return `<div class="h-msg${fresh ? " fresh" : ""}"><span class="m-role ${esc(m.role)}">${esc(m.role)}</span><span class="h-n">#${i + 1}</span><span class="h-t">${esc(t)}</span>${fresh && i > 0 ? `<span class="h-new">new</span>` : ""}</div>`;
    }).join("");
    return `<details class="a-det a-hist" open><summary>History sent to the LLM in this call: <b>${messages.length} message${messages.length === 1 ? "" : "s"}</b> (all of them, every call)</summary><div class="h-sys">The system prompt (instructions and tool list) is sent first, separately, on every call. Then this list, top to bottom:</div><div class="h-list">${rows}</div></details>`;
  }

  function stepCard(n, sent, messages) {
    const el = document.createElement("div");
    el.className = "a-step";
    el.innerHTML = `<header><span><b>Step ${n}</b> · LLM call</span><span>sending ${sent} message${sent === 1 ? "" : "s"}</span></header>${histHTML(messages || [], lastSent)}<div class="a-wait" data-wait>Waiting for the model… <span data-secs>0</span> s</div><div class="a-live" data-live hidden></div><div data-body></div>`;
    $("chain").appendChild(el);
    el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const s = { el, full: "", started: Date.now() };
    s.timer = setInterval(() => { const x = el.querySelector("[data-secs]"); if (x) x.textContent = Math.floor((Date.now() - s.started) / 1000); }, 500);
    return s;
  }
  const endWait = (s) => { if (!s) return; clearInterval(s.timer); const w = s.el.querySelector("[data-wait]"); if (w) w.remove(); };
  const addRow = (s, html) => { const d = document.createElement("div"); d.innerHTML = html; s.el.querySelector("[data-body]").appendChild(d.firstElementChild); };
  const short = (v, n = 700) => { const t = typeof v === "string" ? v : JSON.stringify(v); return t.length > n ? t.slice(0, n) + "…" : t; };

  function renderTotals(t, wall) {
    $("totals").innerHTML = `<span>LLM calls <b>${t.calls}</b></span><span>tokens in/out <b>${t.input}/${t.output}</b></span><span>cost <b>${B.usd(t.cost_usd)}</b></span><span>time <b>${(wall / 1000).toFixed(1)} s</b></span>`;
  }

  // The tool-count meter: how many tools are in the model's prompt versus how many exist.
  function drawMeter(d) {
    const el = $("meter");
    if (d.model_sees == null) return;
    el.hidden = false;
    const pct = Math.max(1, Math.round((d.model_sees / Math.max(d.catalog, 1)) * 100));
    const tokens = d.tokens_if_all_listed ? `<div class="m-tok">Listing every tool would cost about <b>${d.tokens_if_all_listed.toLocaleString()}</b> tokens on every call. Deferral sends about <b>${(d.tokens_advertised || 0).toLocaleString()}</b> (+ the tools it finds).</div>` : "";
    const found = d.discovered && d.discovered.length ? `<div class="m-tok">Found with search_tools: ${d.discovered.map((n) => `<span class="a-code">${esc(n)}</span>`).join(" ")}</div>` : "";
    const offline = d.server_online ? "" : `<div class="m-tok">The tool server is offline: only the local tools exist. Start it with <span class="a-code">python mcp_server/server.py</span>.</div>`;
    el.innerHTML = `<div class="m-top"><span>The model sees <b>${d.model_sees}</b> tools</span><span>the catalog has <b>${d.catalog}</b></span><span>search: <b>${esc(d.search || "none")}</b></span><span>role: <span class="pill ${esc(d.role)}">${esc(d.role)}</span></span></div><div class="m-bar"><div class="m-fill" style="width:${pct}%"></div></div>${tokens}${found}${offline}`;
  }

  async function answerApproval(id, approve, card) {
    card.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try {
      const r = await fetch(B.url() + "/ai/agent/approve", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ id, approve }) });
      if (!r.ok) card.querySelector(".ap-note").textContent = "That approval is no longer waiting (it timed out).";
    } catch (e) { card.querySelector(".ap-note").textContent = "Could not reach the server: " + e.message; }
  }

  function handle(ev, d) {
    const s = steps[d.step] || current;
    if (ev === "start") {
      $("chainSub").textContent = `${d.model} · up to ${d.max_steps} steps`;
    } else if (ev === "meter") {
      drawMeter(d);
    } else if (ev === "ui") {
      // A tool made a Prefab UI. It is a self-contained page served by the tool server on this computer; show it right here.
      let ok = false;
      try { const u = new URL(d.url); ok = u.protocol === "http:" && (u.hostname === "127.0.0.1" || u.hostname === "localhost"); } catch (_) {}
      const el = document.createElement("div");
      el.className = "a-step a-ui";
      el.innerHTML = ok
        ? `<header><b>${esc(d.title)} · built with Prefab</b><span><a href="${esc(d.url)}" target="_blank" rel="noopener">Open in a tab</a></span></header><iframe class="ui-frame" src="${esc(d.url)}" title="${esc(d.title)}"></iframe><div class="muted">Made by the tool ${esc(d.tool_name)} on the MCP server: Python builds the UI, this page only shows it.</div>`
        : `<header><b>${esc(d.title)}</b></header><div class="a-row">Not shown: the UI address is not on this computer (${esc(d.url)}).</div>`;
      $("chain").appendChild(el);
      el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    } else if (ev === "permission") {
      if (!s) return;
      const word = { refused: ["Refused", "The tool server refused: this agent's role is read_only and the tool changes data."], approved: ["Approved", "You approved it: the call is repeated once as editor."], denied: ["Not approved", "Nothing was changed. The model is told, and will explain it in its answer."] }[d.status];
      addRow(s, `<div class="a-row a-perm ${d.status === "approved" ? "approved" : ""}"><span class="a-label">${word[0]}</span> <span class="a-code">${esc(d.tool_name)}(${esc(JSON.stringify(d.tool_args))})</span><br><span class="muted">${word[1]}</span></div>`);
      const card = $("chain").querySelector(".approve-card:not([data-done])");
      if (card && d.status !== "refused") { card.dataset.done = "1"; card.querySelector(".btns").hidden = true; }
    } else if (ev === "approval_needed") {
      if (!s) return;
      const live = !replayTimer;
      const el = document.createElement("div");
      el.className = "approve-card";
      el.innerHTML = `<b>Approval needed</b><div class="a-row">The agent wants to run <span class="a-code">${esc(d.tool_name)}(${esc(JSON.stringify(d.tool_args))})</span>. This changes your saved trips.</div>${live ? `<div class="btns"><button class="btn primary" data-ok>Approve</button><button class="btn ghost" data-no>Don't approve</button></div>` : `<div class="muted">(Replay: nobody to ask.)</div>`}<div class="muted ap-note"></div>`;
      if (live) { el.querySelector("[data-ok]").onclick = () => answerApproval(d.id, true, el); el.querySelector("[data-no]").onclick = () => answerApproval(d.id, false, el); }
      s.el.appendChild(el);
    } else if (ev === "step_start") {
      calls = d.step;
      current = steps[d.step] = stepCard(d.step, d.messages_sent, d.messages);
      lastSent = (d.messages || []).length;
      drawMemory(d.messages || []);
      $("totals").innerHTML = `<span>LLM calls <b>${calls}</b></span>`;
    } else if (ev === "attempt") {
      if (d.attempt > 1 && s) { addRow(s, `<div class="a-row a-guard"><span class="a-label">Retry</span> The reply failed Pydantic validation. Asking once more, with the error message.</div>`); }
    } else if (ev === "request") {
      if (s) s.request = d;
    } else if (ev === "delta") {
      if (!s) return;
      endWait(s);
      s.full = d.full != null ? d.full : s.full + d.delta;
      const live = s.el.querySelector("[data-live]"); live.hidden = false; live.textContent = s.full; live.scrollTop = live.scrollHeight;
    } else if (ev === "step") {
      if (!s) return;
      endWait(s);
      s.el.querySelector("[data-live]").hidden = true;
      const hd = s.el.querySelector("header span:last-child");
      hd.textContent += ` · ${B.ms(d.latency_ms)}`;
      addRow(s, `<div class="a-row a-thought"><span class="a-label">Thought</span> ${esc(d.thought)}</div>`);
      if (d.tool_name) addRow(s, `<div class="a-row a-act"><span class="a-label">Action</span> call <span class="a-code">${esc(d.tool_name)}(${esc(JSON.stringify(d.tool_args))})</span></div>`);
      else addRow(s, `<div class="a-row a-act"><span class="a-label">Action</span> final answer</div>`);
      appendMemory(d.added, `reply of step ${d.step}`);
      const raw = s.full ? `<details class="a-det"><summary>Raw JSON the model streamed</summary><pre>${esc(s.full)}</pre></details>` : "";
      const req = s.request ? `<details class="a-det"><summary>Exact request sent to ${esc(s.request.model || "the model")} (API key hidden)</summary><pre>${esc(JSON.stringify(s.request.body, null, 1))}</pre></details>` : "";
      addRow(s, `<div>${raw}${req}</div>`);
    } else if (ev === "tool_result") {
      if (!s) return;
      const v = d.via || {};
      if (v.proxy === "search_tools") addRow(s, `<div class="a-row a-via"><span class="a-label">Door 1 of 2</span> <span class="a-code">search_tools</span> asked the tool server <i>"${esc(v.query)}"</i> and got back ${(v.returned || []).map((n) => `<span class="a-code">${esc(n)}</span>`).join(" ") || "nothing"}. Only these now enter the model's context.</div>`);
      else if (v.proxy === "call_tool") addRow(s, `<div class="a-row a-via"><span class="a-label">Door 2 of 2</span> <span class="a-code">call_tool</span> ran <span class="a-code">${esc(v.name)}</span> on the tool server as <b>${esc(v.role)}</b>${v.found_by_query ? `; it was found by searching <i>"${esc(v.found_by_query)}"</i>` : ""}.</div>`);
      addRow(s, `<div class="a-row a-res${d.ok ? "" : " err"}"><span class="a-label">${d.ok ? "Result" : "Error"}</span> <span class="a-code">${esc(short(d.result))}</span> <span class="muted">· ${d.tool_ms} ms, run by Python, not the LLM</span></div>`);
      if (!d.ok) addRow(s, `<div class="a-row muted">The error text goes back to the model so it can fix its next call.</div>`);
      appendMemory(d.added, d.ok ? "tool result" : "tool error");
    } else if (ev === "guardrail") {
      if (!s) return;
      endWait(s);
      s.el.querySelector("[data-live]").hidden = true;
      const t = B.partialString(s.full, "thought");
      if (t) addRow(s, `<div class="a-row a-thought"><span class="a-label">Thought</span> ${esc(t)}</div>`);
      appendMemory(d.added, "rejected reply, then the guardrail's note");
      addRow(s, `<div class="a-row a-guard"><span class="a-label">Guardrail</span> <b>Blocked</b>: ${esc(d.message)}.<br><span class="muted">Thrown away: ${esc(short(d.answer_thrown_away, 300))}</span><br><span class="muted">The model is told to use the tools and try again.</span></div>`);
    } else if (ev === "error") {
      if (s) endWait(s);
      const el = document.createElement("div");
      el.className = "a-step a-error";
      el.innerHTML = `<b>Stopped</b><div class="a-row">${esc(d.message)}</div>`;
      $("chain").appendChild(el);
    } else if (ev === "done") {
      Object.values(steps).forEach(endWait);
      renderTotals(d.totals, d.wall_ms);
      if (d.final_answer) {
        const el = document.createElement("div");
        el.className = "a-step a-final";
        el.innerHTML = `<header><b>Final answer</b><span>${esc(d.model)}</span></header><div class="answer">${esc(d.final_answer)}</div>`;
        $("chain").appendChild(el);
        el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    } else if (ev === "saved") {
      $("replayNote").textContent = `Log saved: ${d.log}`;
    }
  }

  // ---------- run / replay ----------
  function setBusy(b) {
    running = b;
    $("runBtn").textContent = b ? "Stop" : "Run agent";
    $("runBtn").type = b ? "button" : "submit";
    $("replayBtn").textContent = replayTimer ? "Stop replay" : "Replay";
    $("replayBtn").disabled = (running && !replayTimer) || !$("runSel").value;
  }
  function banner(html) { $("serverBanner").hidden = !html; $("serverBanner").innerHTML = html || ""; }

  async function run() {
    if (replayTimer) { clearTimeout(replayTimer); replayTimer = null; }
    const question = $("agentQ").value.trim();
    if (!question) { $("agentQ").focus(); return; }
    resetView();
    banner("");
    rec = []; t0 = performance.now();
    controller = new AbortController();
    setBusy(true);
    const payload = { provider: $("provSel").value, role: $("roleSel").value, question, bookings: $("dataSel").value === "mine" ? bookings : null };
    let model = "";
    try {
      await B.stream("/ai/agent", payload, (ev, d) => {
        if (ev === "start") model = d.model;
        const slim = ev === "delta" ? { step: d.step, delta: d.delta } : d; // a delta's "full" text is rebuilt on replay
        rec.push({ t: Math.round(performance.now() - t0), ev, d: slim });
        handle(ev, d);
      }, controller.signal);
      await saveRun({ id: String(Date.now()), label: `${new Date().toLocaleTimeString()} · ${model} · ${question.slice(0, 50)}`, question, events: rec });
    } catch (e) {
      if (e.name === "AbortError") { handle("error", { message: "Stopped by you." }); }
      else {
        banner(esc(e.message));
        handle("error", { message: e.message });
      }
    } finally {
      controller = null;
      Object.values(steps).forEach(endWait);
      setBusy(false);
    }
  }

  async function replay() {
    if (replayTimer) { clearTimeout(replayTimer); replayTimer = null; Object.values(steps).forEach(endWait); setBusy(false); return; }
    const run = (await listRuns()).find((r) => r.id === $("runSel").value);
    if (!run) return;
    const speed = Number($("speedSel").value) || 1;
    resetView(); banner("");
    $("agentQ").value = run.question;
    $("replayNote").textContent = "Replaying a recording: no model is called.";
    let i = 0;
    replayTimer = 1; setBusy(false);
    const next = () => {
      if (i >= run.events.length) { replayTimer = null; setBusy(false); return; }
      const e = run.events[i++];
      handle(e.ev, e.d);
      const nxt = run.events[i];
      if (!nxt) { replayTimer = null; setBusy(false); return; }
      let gap = nxt.t - e.t;
      if (gap > 1500) gap = 600;       // a long wait for the first token is shortened
      replayTimer = setTimeout(next, Math.max(0, gap / speed));
    };
    next();
  }

  // ---------- start ----------
  async function init() {
    $("agentChips").innerHTML = QUESTIONS.map((q) => `<button type="button" class="chip-btn" data-q="${esc(q)}">${esc(q)}</button>`).join("");
    $("agentChips").onclick = (e) => { const b = e.target.closest("[data-q]"); if (b) $("agentQ").value = b.dataset.q; };
    $("agentForm").onsubmit = (e) => { e.preventDefault(); if (!running) run(); };
    $("runBtn").onclick = () => { if (running) controller && controller.abort(); };
    $("replayBtn").onclick = replay;
    $("chain").onclick = (e) => { const m = e.target.closest(".h-msg"); if (m) m.classList.toggle("open"); };
    try { $("histToggle").checked = localStorage.getItem("ft_agent_hist") !== "0"; } catch (_) {}
    const applyHist = () => { $("chain").classList.toggle("hide-hist", !$("histToggle").checked); try { localStorage.setItem("ft_agent_hist", $("histToggle").checked ? "1" : "0"); } catch (_) {} };
    $("histToggle").onchange = applyHist; applyHist();
    $("mem").onclick = (e) => { const m = e.target.closest(".m-msg"); if (m) m.classList.toggle("open"); };
    $("agentQ").value = QUESTIONS[0];
    await fillRuns();

    await self.FT_ENV.loadEnv(); // sets the server URL from .env WINGSPAN_SERVER
    try { bookings = (await chrome.storage.local.get("ft_agent_bookings")).ft_agent_bookings || null; } catch (_) {}
    $("dataSel").innerHTML = `${bookings && bookings.length ? `<option value="mine">My Gmail bookings (${bookings.length})</option>` : ""}<option value="demo">Synthetic demo bookings (9)</option>`;
    try {
      health = await B.health();
      if (B.outdated(health.version)) banner(esc(new B.ServerOutdated(health.version).message));
      const p = health.providers;
      $("provSel").innerHTML = ["gemini_lite", "gemini", "claude"].filter((k) => p[k]).map((k) => `<option value="${k}">${esc(p[k].model)}${p[k].key ? "" : " (no key)"}</option>`).join("");
      const em = health.email || {};
      const m = health.mcp || {};
      const mcpNote = m.online ? ` · tool server online (${m.catalog} tools)` : " · tool server offline (python mcp_server/server.py)";
      const emailNote = em.configured ? ` · email to ${em.to}${em.dry_run ? " (dry run: saved to a file)" : ""}` : " · email not set up (see .env.example)";
      $("envLine").textContent = `Python server ${health.version} · ${p.gemini_lite ? p.gemini_lite.model : ""} is the default${mcpNote}${emailNote}`;
    } catch (e) {
      $("envLine").textContent = "Python server not reachable";
      banner(esc(e.message));
      $("provSel").innerHTML = `<option value="gemini_lite">gemini-3.1-flash-lite</option><option value="gemini">gemini-3.5-flash</option><option value="claude">claude-haiku-5-5</option>`;
    }
  }
  init();
})();
