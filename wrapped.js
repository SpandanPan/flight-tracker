// "Your flying year": a Spotify-Wrapped-style story of the period on screen, written by Gemini Flash or
// Claude Haiku through the Python server. The title, persona and story stream in live (read out of the unfinished JSON); once the
// full object passes WRAPPED_SCHEMA (one retry with the errors if not), chapters and superlatives animate in.
// Every live run is recorded and can be replayed at 0.5x-5x without calling the model; the request JSON and
// the streaming response show side by side in the panel at the bottom.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let ctx = null, controller = null, player = null, provider = "gemini", lastStory = "", restartAfterStop = false, insp = null;

  function mount(c) {
    ctx = c;
    insp = self.FT_INSPECTOR.create($("wrappedInspector"), { title: "Request and response" });
    insp.onReplay(replay);
    insp.onStop(stopReplay);
    $("wrappedOpen").onclick = open;
    $("wrappedClose").onclick = () => close();
    $("wrappedBack").onclick = () => close();
    // The story window gets its own history entry, so the browser's Back button returns to the dashboard too.
    if (location.hash === "#flying-year") history.replaceState(null, "", location.pathname + location.search);
    addEventListener("popstate", () => { if (!$("wrapped").hidden && location.hash !== "#flying-year") close(true); });
    $("wrappedAgain").onclick = () => (controller ? controller.abort() : generate());
    $("wrappedCopy").onclick = () => lastStory && navigator.clipboard.writeText(lastStory);
    $("wrappedJsonBtn").onclick = () => {
      const box = $("wrappedInspector"); box.hidden = !box.hidden;
      $("wrappedJsonBtn").textContent = box.hidden ? "Show request and response" : "Hide request and response";
    };
    // Switching model is always allowed: a story still being written is stopped and restarted with the new model.
    $("wrappedProvider").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b || b.dataset.v === provider) return;
      setProvider(b.dataset.v);
      if (player) stopReplay();
      if (controller) { restartAfterStop = true; controller.abort(); } else generate();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("wrapped").hidden) close(); });
  }

  async function refreshTraces(selectId) {
    insp.setTraces(await self.FT_TRACE.list("wrapped"));
    if (selectId) insp.select(selectId);
  }

  function setProvider(p) {
    provider = ["gemini", "gemini_lite", "claude"].includes(p) ? p : "gemini";
    $("wrappedProvider").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.v === provider));
  }

  // Opening shows the latest recording if there is one (no model call); "Write it again" makes a new one.
  async function open() {
    setProvider(ctx.getProvider());
    $("wrapped").hidden = false;
    if (location.hash !== "#flying-year") history.pushState({ wrapped: true }, "", "#flying-year");
    document.body.style.overflow = "hidden";
    requestAnimationFrame(() => $("wrapped").classList.add("show"));
    const traces = await self.FT_TRACE.list("wrapped");
    insp.setTraces(traces);
    if (traces.length) showInstantly(traces[0]); // no model call: show the latest recording
    else generate();
  }

  // Renders a recording's final state at once (used when opening, so no model call is made).
  function showInstantly(trace) {
    if (trace.provider) setProvider(trace.provider);
    reset(trace.eyebrow || "Your flying year");
    const ui = view(trace.model, "", null, trace.eyebrow);
    const when = new Date(trace.createdAt).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const p = self.FT_TRACE.play(trace, 1, {
      attempt: ui.attempt, request: ui.request, text: ui.text,
      done: (res) => ui.done(res, ` · <span class="chip replay">recording from ${when} · press Replay or drag the timeline to watch it stream, or Write it again for a new one</span>`),
    }, { startAt: Infinity });
    p.stop();
  }

  function close(fromHistory) {
    if (!fromHistory && location.hash === "#flying-year") { history.back(); return; } // popstate closes it
    if (controller) controller.abort();
    if (player) stopReplay();
    $("wrapped").classList.remove("show");
    document.body.style.overflow = "";
    setTimeout(() => ($("wrapped").hidden = true), 250);
  }

  function reset(eyebrow) {
    $("wrappedEyebrow").textContent = eyebrow;
    $("wrappedTitle").textContent = "";
    $("wrappedPersona").textContent = "";
    $("wrappedPersona").hidden = true;
    $("wrappedStory").textContent = "";
    $("wrappedChapters").innerHTML = "";
    $("wrappedSupers").innerHTML = "";
    $("wrappedClosing").textContent = "";
    $("wrappedBody").classList.remove("done");
    insp.reset();
  }

  // The same callbacks drive a live run and a replay.
  // clock(): ms since the call started; in a replay it is the recorded time
  function view(model, label, clock, eyebrow) {
    let retrying = false, gotText = false, timer = null;
    const t0 = performance.now();
    const elapsed = clock || (() => performance.now() - t0);
    const startTimer = () => {
      if (timer) return;
      timer = setInterval(() => {
        if (gotText) return;
        $("wrappedMeta").innerHTML = `<span class="pulse-dot"></span> ${label}Waiting for ${esc(model)}… ${(elapsed() / 1000).toFixed(1)} s`;
      }, 100);
    };
    const stopTimer = () => { clearInterval(timer); timer = null; };
    startTimer();
    $("wrappedBody").classList.add("streaming");
    return {
      reset() { retrying = false; gotText = false; reset(eyebrow || "Your flying year"); $("wrappedBody").classList.add("streaming"); startTimer(); },
      attempt(i) { insp.attempt(i); if (i > 0) retrying = true; },
      request(info) { insp.request(info); },
      text(d, full) {
        gotText = true;
        insp.text(d);
        const S = self.FT_BACKEND;
        const title = S.partialString(full, "title"), persona = S.partialString(full, "persona"), story = S.partialString(full, "story");
        if (title) $("wrappedTitle").textContent = title;
        if (persona) { $("wrappedPersona").hidden = false; $("wrappedPersona").textContent = persona; }
        if (story) $("wrappedStory").textContent = story;
        $("wrappedMeta").innerHTML = `<span class="pulse-dot${retrying ? " warn" : ""}"></span> ${label}${retrying ? "Fixing the JSON after a failed check · " : ""}Writing with ${esc(model)} · ${full.length.toLocaleString()} chars · ${(elapsed() / 1000).toFixed(1)} s`;
      },
      done(res, extra = "") { stopTimer(); $("wrappedBody").classList.remove("streaming"); insp.done(res); render(res, model, extra); },
      cancel() { stopTimer(); $("wrappedBody").classList.remove("streaming"); },
    };
  }

  async function generate() {
    if (player) stopReplay();
    const stats = ctx.getStats();
    const bookings = ctx.getBookings();
    const model = ctx.modelFor(provider);
    reset(`Your flying year · ${stats.period}`);
    if (!stats.flights) {
      $("wrappedTitle").textContent = "No flights yet";
      $("wrappedStory").textContent = "Sync Gmail or pick a longer period, then come back for your year in review.";
      $("wrappedMeta").textContent = "";
      return;
    }

    controller = new AbortController();
    $("wrappedAgain").textContent = "Stop";
    insp.setBusy(true);
    const ui = view(model, "");
    const rec = self.FT_TRACE.recorder({ feature: "wrapped", label: `${stats.period} · ${stats.flights} flights`, provider, model, eyebrow: `Your flying year · ${stats.period}` });
    try {
      const res = await self.FT_BACKEND.run("wrapped", { stats, bookings }, { provider, signal: controller.signal, ...rec.hooks(ui) });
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
      if (!restartAfterStop) {
        $("wrappedTitle").textContent = e.name === "AbortError" ? "Stopped" : "Couldn't write the story";
        $("wrappedStory").textContent = e.name === "AbortError" ? "" : e.message;
        $("wrappedMeta").textContent = "";
      }
    } finally {
      controller = null;
      insp.setBusy(false);
      $("wrappedAgain").textContent = "Write it again";
      if (restartAfterStop) { restartAfterStop = false; generate(); }
    }
  }

  // ---- replay at 0.5x-5x with a seekable timeline ----
  let replayUi = null;
  function stopReplay() {
    if (player) { player.stop(); player = null; }
    if (replayUi) { replayUi.cancel(); replayUi = null; }
    insp.detach();
    $("wrappedBody").classList.remove("streaming");
  }

  function replay(trace, speed, opts = {}) {
    if (!trace) return stopReplay();
    if (controller) return;
    if (player) stopReplay();
    if (trace.provider) setProvider(trace.provider);
    reset(trace.eyebrow || "Your flying year");
    let p = null;
    const ui = view(trace.model, `<span class="chip replay">Replay</span> `, () => (p ? p.info().recordedMs : 0), trace.eyebrow);
    replayUi = ui;
    p = player = self.FT_TRACE.play(trace, speed, {
      reset: ui.reset, attempt: ui.attempt, request: ui.request, text: ui.text,
      done: (res) => ui.done(res, ` · <span class="chip replay">replay</span>`),
    }, insp.playerOpts({ startAt: opts.startAt }));
    insp.attach(p, trace, opts);
  }

  function render(res, model, extra = "") {
    const R = self.FT_BACKEND;
    if (!res) return;
    if (!res.ok) {
      const aborted = /abort/i.test(res.error || "");
      $("wrappedStory").textContent = aborted ? "Stopped." : res.callFailed ? `The call to the model failed: ${res.error}` : `The reply didn't pass the schema after one retry: ${((res.attempts || []).at(-1)?.errors || [res.error]).slice(0, 3).join("; ")}`;
      $("wrappedMeta").innerHTML = aborted ? "" : `<span class="chip bad">invalid JSON</span>${extra}`;
      return;
    }
    const d = res.data;
    lastStory = `${d.title}\n${d.persona}\n\n${d.story}\n\n${d.closing_line}`;
    $("wrappedTitle").textContent = d.title;
    $("wrappedPersona").hidden = false; $("wrappedPersona").textContent = d.persona;
    $("wrappedStory").textContent = d.story;
    $("wrappedChapters").innerHTML = d.chapters.map((c, i) => `<li style="animation-delay:${i * 90}ms"><span class="when">${esc(c.when)}</span><span class="what">${esc(c.headline)}</span></li>`).join("");
    $("wrappedSupers").innerHTML = d.superlatives.map((s, i) => `<div class="sup" style="--sc:var(--c${(i % 8) + 1});animation-delay:${200 + i * 90}ms"><span>${esc(s.label)}</span><b>${esc(s.value)}</b></div>`).join("");
    $("wrappedClosing").textContent = d.closing_line;
    $("wrappedBody").classList.add("done");
    const badge = res.retried ? `<span class="chip warn">valid JSON after 1 retry</span>` : `<span class="chip ok">valid JSON ✓</span>`;
    const by = res.validator ? ` <span class="chip">validated in Python by ${esc(res.validator)}</span>` : "";
    $("wrappedMeta").innerHTML = `${badge}${by} ${esc(model)} · first token ${R.ms(res.ttftMs)} · total ${R.ms(res.latencyMs)} · ${(res.usage?.input || 0).toLocaleString()} in / ${(res.usage?.output || 0).toLocaleString()} out${res.thoughtTokens ? ` (${res.thoughtTokens.toLocaleString()} thinking)` : ""} · ${R.usd(res.costUSD)}${extra}`;
  }

  self.FT_WRAPPED = { mount };
})();
