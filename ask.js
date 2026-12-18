// "Ask Wingspan": questions about your own flights, answered by Gemini Flash or Claude Haiku.
// The Python server (python/server.py) makes the model call; the reply is a JSON object (Pydantic model Answer). While it streams, the "answer" text is pulled out of the
// unfinished JSON and shown live; when the stream ends the whole object is validated (retry once on failure)
// and the figures, PNR chips and follow-up questions appear.
// Every live call is recorded (request, chunk timings, retries, result) and can be replayed at 0.5x-5x
// with no model call, which is handy for demo videos. The inspector shows the request JSON and the
// streaming response side by side, live and in replay.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const R = self.FT_BACKEND;

  const SUGGESTIONS = [
    "How much did I spend on flights in this period?",
    "Which airline do I fly most, and which is cheapest per km?",
    "Summarise my flying in this period in three lines",
    "Which route should I book earlier to save money?",
    "How many hours have I spent in the air?",
  ];

  let ctx = null;          // { getBookings, getEnv, onProviderChange, onCallLogged }
  let controller = null;   // AbortController of the running request
  let player = null;       // running replay
  let provider = "gemini";
  let restartAfterStop = false;
  let insp = null;

  function mount(c) {
    ctx = c;
    provider = c.provider || "gemini";
    insp = self.FT_INSPECTOR.create($("askInspector"), { title: "Request and response" });
    insp.onReplay(replay);
    insp.onStop(stopReplay);
    refreshTraces();
    $("askChips").innerHTML = SUGGESTIONS.map((s) => `<button class="chip-btn" data-q="${esc(s)}">${esc(s)}</button>`).join("");
    $("askChips").onclick = (e) => { const b = e.target.closest("[data-q]"); if (b) { $("askInput").value = b.dataset.q; ask(); } };
    $("askFollow").onclick = (e) => { const b = e.target.closest("[data-q]"); if (b) { $("askInput").value = b.dataset.q; ask(); } };
    $("askForm").onsubmit = (e) => { e.preventDefault(); controller ? stop() : ask(); };
    $("askProvider").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b || b.dataset.v === provider) return;
      setProvider(b.dataset.v);
      ctx.onProviderChange && ctx.onProviderChange(provider);
      if (controller) { restartAfterStop = true; controller.abort(); }
    });
    $("askInspToggle").onclick = () => {
      const box = $("askInspector"); box.hidden = !box.hidden;
      $("askInspToggle").textContent = box.hidden ? "Show request and response" : "Hide request and response";
      try { localStorage.setItem("ft_insp_hidden", box.hidden ? "1" : "0"); } catch (_) {}
    };
    try { if (localStorage.getItem("ft_insp_hidden") === "1") $("askInspToggle").click(); } catch (_) {}
    setProvider(provider);
  }

  async function refreshTraces(selectId) {
    insp.setTraces(await self.FT_TRACE.list("ask"));
    if (selectId) insp.select(selectId);
  }

  function setProvider(p) {
    provider = ["gemini", "gemini_lite", "claude"].includes(p) ? p : "gemini";
    $("askProvider").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === provider));
  }

  function stop() { if (controller) controller.abort(); }

  function setBusy(busy) {
    $("askBtn").textContent = busy ? "Stop" : "Ask";
    $("askBtn").classList.toggle("stop", busy);
    $("askOut").classList.toggle("streaming", busy);
    insp.setBusy(busy);
  }

  // ---- the answer card: the same functions drive live calls and replays ----
  // clock(): ms since the call started; in a replay it is the recorded time, so "Waiting… 64 s" stays true
  function view(model, label, clock) {
    let gotText = false, attemptNo = 0, timer = null;
    const t0 = performance.now();
    const elapsed = clock || (() => performance.now() - t0);
    const startTimer = () => {
      if (timer) return;
      timer = setInterval(() => {
        if (gotText) return;
        $("askMeta").innerHTML = `<span class="pulse-dot"></span> ${label}Waiting for ${esc(model)}… ${(elapsed() / 1000).toFixed(1)} s`;
      }, 100);
    };
    const stopTimer = () => { clearInterval(timer); timer = null; };
    startTimer();
    const ui = {
      start() {
        $("askOut").hidden = false;
        $("askAnswer").textContent = "";
        $("askFigures").innerHTML = ""; $("askPnrs").innerHTML = ""; $("askFollow").innerHTML = "";
        insp.reset();
      },
      reset() { gotText = false; attemptNo = 0; ui.start(); $("askOut").classList.add("streaming"); startTimer(); },
      attempt(i) {
        attemptNo = i;
        insp.attempt(i);
        if (i > 0) $("askMeta").innerHTML = `<span class="pulse-dot warn"></span> ${label}Reply didn't match the schema, asking again with the errors…`;
      },
      request(info) { insp.request(info); },
      text(d, full) {
        gotText = true;
        insp.text(d);
        const live = R.partialString(full, "answer");
        if (live) $("askAnswer").textContent = live;
        $("askMeta").innerHTML = `<span class="pulse-dot"></span> ${label}Streaming from ${esc(model)} · ${full.length.toLocaleString()} chars · ${(elapsed() / 1000).toFixed(1)} s${attemptNo ? " · retry" : ""}`;
      },
      done(res, extra = "") {
        stopTimer();
        $("askOut").classList.remove("streaming");
        insp.done(res);
        render(res, model, extra);
      },
      cancel() { stopTimer(); },
    };
    return ui;
  }

  async function ask() {
    if (player) stopReplay();
    const question = $("askInput").value.trim();
    if (!question) return;
    const bookings = ctx.getBookings();
    const model = ctx.modelFor(provider);

    $("askOut").hidden = false;
    if (!bookings.length) {
      $("askAnswer").textContent = "There are no bookings in this period yet. Sync Gmail or pick a longer period first.";
      $("askMeta").textContent = ""; return;
    }

    const ui = view(model, "");
    ui.start();
    const rec = self.FT_TRACE.recorder({ feature: "ask", label: question, provider, model });
    controller = new AbortController();
    setBusy(true);
    try {
      const res = await R.run("ask", { question, bookings }, { provider, signal: controller.signal, ...rec.hooks(ui) });
      rec.trace.model = res.model;
      if (!restartAfterStop) {
        ui.done(res);
        const trace = rec.finish(res);
        await self.FT_TRACE.save(trace);
        await refreshTraces(trace.id);
        ctx.onCallLogged && ctx.onCallLogged();
      } else ui.cancel();
    } catch (e) {
      ui.cancel();
      $("askAnswer").innerHTML = `<span class="err">${esc(e.name === "AbortError" ? "Stopped." : e.message)}</span>`;
      $("askMeta").textContent = "";
      if (e.name === "ServerDown") ctx.onServerDown && ctx.onServerDown();
    } finally {
      controller = null;
      setBusy(false);
      if (restartAfterStop) { restartAfterStop = false; ask(); }
    }
  }

  // ---- replay a recording at 0.5x-5x with a seekable timeline (no model call) ----
  function stopReplay() {
    if (player) { player.stop(); player = null; }
    if (replayUi) { replayUi.cancel(); replayUi = null; }
    insp.detach();
    $("askOut").classList.remove("streaming");
  }

  let replayUi = null;
  function replay(trace, speed, opts = {}) {
    if (!trace) return stopReplay();
    if (controller) return;
    if (player) stopReplay();
    $("askInput").value = trace.label || "";
    if (trace.provider) setProvider(trace.provider);
    const when = new Date(trace.createdAt).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    let p = null;
    const ui = view(trace.model, `<span class="chip replay">Replay</span> `, () => (p ? p.info().recordedMs : 0));
    replayUi = ui;
    ui.start();
    $("askOut").classList.add("streaming");
    p = player = self.FT_TRACE.play(trace, speed, {
      reset: ui.reset, attempt: ui.attempt, request: ui.request, text: ui.text,
      done: (res) => ui.done(res, ` · <span class="chip replay">replay · recorded ${when}</span>`),
    }, insp.playerOpts({ startAt: opts.startAt }));
    insp.attach(p, trace, opts);
  }

  function render(res, model, extra = "") {
    if (!res) return;
    const a = res.attempts && res.attempts[res.attempts.length - 1];
    if (!res.ok) {
      const aborted = /abort/i.test(res.error || "");
      $("askAnswer").innerHTML = `<span class="err">${aborted ? "Stopped." : (res.callFailed ? "The call to the model failed:" : "The model's reply still didn't match the schema after one retry:")}</span>${aborted ? "" : `<ul class="errlist">${(a?.errors || [res.error]).slice(0, 6).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`}`;
    } else {
      const d = res.data;
      $("askAnswer").textContent = d.answer;
      $("askFigures").innerHTML = d.key_figures.map((f) => `<div class="fig"><span>${esc(f.label)}</span><b>${esc(f.value)}</b></div>`).join("");
      $("askPnrs").innerHTML = d.referenced_pnrs.length ? `<span class="muted">Based on</span> ${d.referenced_pnrs.map((p) => `<code class="pnr">${esc(p)}</code>`).join(" ")}` : "";
      $("askFollow").innerHTML = d.follow_up_questions.map((q) => `<button class="chip-btn" data-q="${esc(q)}">${esc(q)}</button>`).join("");
    }
    const badge = res.ok
      ? (res.retried ? `<span class="chip warn">valid JSON after 1 retry</span>` : `<span class="chip ok">valid JSON ✓</span>`)
      : `<span class="chip bad">invalid JSON</span>`;
    const by = res.validator ? ` <span class="chip">validated in Python by ${esc(res.validator)}</span>` : "";
    $("askMeta").innerHTML = `${badge}${by} ${esc(model)} · first token ${R.ms(res.ttftMs)} · total ${R.ms(res.latencyMs)} · ${(res.usage?.input || 0).toLocaleString()} in / ${(res.usage?.output || 0).toLocaleString()} out tokens${res.thoughtTokens ? ` (${res.thoughtTokens.toLocaleString()} thinking)` : ""} · ${R.usd(res.costUSD)}${res.truncated ? ' · <span class="chip warn">hit the token limit</span>' : ""}${extra}`;
  }

  self.FT_ASK = { mount, setProvider, stop, refreshTraces };
})();
