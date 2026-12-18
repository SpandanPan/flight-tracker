// Records a live LLM call (every request sent, every streamed chunk with its timestamp, retries and the
// final result) so it can be replayed later at 0.5x-5x without calling the model again.
//
//   const rec = FT_TRACE.recorder({ feature: "ask", label: "How much did I spend?", provider, model });
//   FT_BACKEND.run(feature, payload, { provider, ...rec.hooks(ui) });   // ui = { attempt, request, text } callbacks
//   rec.finish(result);  FT_TRACE.save(rec.trace);
//
//   const player = FT_TRACE.play(trace, 2, ui, { skipWaits, onTick });  // seek(ms) pause() resume() setSpeed() stop()
(function (root) {
  const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now());
  const KEY = "ft_traces";
  const MAX = 40;

  // Keep what the UI and the tables need; the raw text is rebuilt from the chunks on replay.
  function slimResult(res) {
    if (!res) return null;
    return {
      ok: res.ok, data: res.data, error: res.error, retried: res.retried, validFirstTry: res.validFirstTry, jsonFirstTry: res.jsonFirstTry,
      ttftMs: res.ttftMs, latencyMs: res.latencyMs, usage: res.usage, costUSD: res.costUSD, validator: res.validator,
      thoughtTokens: res.thoughtTokens, truncated: res.truncated, provider: res.provider, model: res.model,
      attempts: (res.attempts || []).map((a) => ({ valid: a.valid, validJSON: a.validJSON, errors: a.errors, ttftMs: a.ttftMs, totalMs: a.totalMs, validator: a.validator })),
    };
  }

  function recorder(meta) {
    const t0 = now();
    const trace = { v: 1, id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`, createdAt: Date.now(), ...meta, events: [] };
    const push = (e) => trace.events.push({ t: Math.round(now() - t0), ...e });
    return {
      trace,
      // Wraps UI callbacks so every event is both shown live and recorded.
      hooks(ui = {}) {
        let full = "";
        return {
          onAttempt: (i) => { full = ""; push({ k: "a", i }); ui.attempt && ui.attempt(i); },
          onRequest: (info) => { push({ k: "r", info }); ui.request && ui.request(info); },
          onText: (d, f) => { full = f; push({ k: "t", d }); ui.text && ui.text(d, f); },
        };
      },
      finish(res) { trace.result = slimResult(res); trace.durationMs = Math.round(now() - t0); return trace; },
    };
  }

  // ---- seekable player ----
  // A clock over a list of timestamped events. You can pause, resume, change speed, and seek to any point
  // (seeking back resets the screen and re-applies everything up to that point in one go).
  // With skipWaits, any silence longer than GAP_MS (e.g. a minute waiting for the first token) plays as
  // SKIP_TO_MS, so a demo doesn't sit on a blank screen; the time shown is still the recorded time.
  const GAP_MS = 2500, SKIP_TO_MS = 900;

  function timeline(events, durationMs, skipWaits) {
    // breakpoints [recorded ms, timeline ms]
    const pts = [[0, 0]];
    let prevR = 0, prevM = 0;
    const times = events.map((e) => e.t).concat([Math.max(durationMs || 0, events.length ? events[events.length - 1].t : 0)]);
    for (const r of times) {
      const gap = r - prevR;
      const m = prevM + (skipWaits && gap > GAP_MS ? SKIP_TO_MS : gap);
      if (r !== prevR) pts.push([r, m]);
      prevR = r; prevM = m;
    }
    const toM = (r) => interp(pts, r, 0, 1), toR = (m) => interp(pts, m, 1, 0);
    return { pts, toM, toR, duration: pts[pts.length - 1][1], recorded: pts[pts.length - 1][0], skipped: pts[pts.length - 1][0] - pts[pts.length - 1][1] };
  }
  function interp(pts, x, from, to) {
    if (x <= pts[0][from]) return pts[0][to];
    for (let i = 1; i < pts.length; i++) {
      const [a, b] = [pts[i - 1], pts[i]];
      if (x <= b[from]) return b[from] === a[from] ? b[to] : a[to] + ((x - a[from]) / (b[from] - a[from])) * (b[to] - a[to]);
    }
    return pts[pts.length - 1][to];
  }

  // opts: { events:[{t,...}], durationMs, speed, skipWaits, startAt (timeline ms), apply(batch), reset(), finish(), onTick(p), onEnd() }
  function createPlayer(opts) {
    const events = opts.events || [];
    const tl = timeline(events, opts.durationMs, !!opts.skipWaits);
    const mt = events.map((e) => tl.toM(e.t));
    let speed = opts.speed > 0 ? opts.speed : 1;
    let pos = 0, cursor = 0, paused = false, ended = false, stopped = false, timer = null, last = 0;

    const info = () => ({ pos, duration: tl.duration, recordedMs: tl.toR(pos), recordedTotal: tl.recorded, skipped: tl.skipped, paused, ended, speed,
                          marks: events.map((e, i) => ({ at: mt[i], e })) });
    const tick = () => opts.onTick && opts.onTick(info());

    function advance(target) {
      const batch = [];
      while (cursor < events.length && mt[cursor] <= target) batch.push(events[cursor++]);
      if (batch.length) opts.apply(batch);
      pos = Math.min(target, tl.duration);
      if (pos >= tl.duration && !ended) {
        ended = true; halt();
        opts.finish && opts.finish();
        opts.onEnd && opts.onEnd();
      }
      tick();
    }
    function loop() {
      const now = performance.now(), dt = now - last; last = now;
      if (!paused && !ended) advance(pos + dt * speed);
    }
    function run() { if (!timer && !stopped) { last = performance.now(); timer = setInterval(loop, 33); } }
    function halt() { if (timer) { clearInterval(timer); timer = null; } }

    const player = {
      seek(m) {
        if (stopped) return;
        m = Math.max(0, Math.min(tl.duration, m));
        if (m < pos || ended) { opts.reset && opts.reset(); cursor = 0; pos = 0; ended = false; }
        advance(m);
        if (!ended && !paused) run();
      },
      pause() { paused = true; halt(); tick(); },
      resume() { if (ended) return player.restart(); paused = false; run(); tick(); },
      restart() { paused = false; player.seek(0); run(); },
      setSpeed(s) { speed = s > 0 ? s : 1; tick(); },
      stop() { stopped = true; halt(); },
      info,
      get ended() { return ended; },
      get paused() { return paused; },
    };
    if (opts.startAt) advance(Math.min(opts.startAt, tl.duration)); else tick();
    if (!ended) run();
    return player;
  }

  // Replays an AI-call trace into ui = { reset, attempt, request, text(d, full), done(result) }.
  // Consecutive text chunks are merged when seeking, so jumping ahead is instant.
  function play(trace, speed, ui = {}, opts = {}) {
    let full = "";
    return createPlayer({
      events: trace.events, durationMs: trace.durationMs, speed, skipWaits: opts.skipWaits, startAt: opts.startAt,
      onTick: opts.onTick, onEnd: opts.onEnd,
      reset() { full = ""; ui.reset && ui.reset(); },
      finish() { ui.done && ui.done(trace.result); },
      apply(batch) {
        let pend = "";
        const flush = () => { if (pend) { full += pend; ui.text && ui.text(pend, full); pend = ""; } };
        for (const e of batch) {
          if (e.k === "t") { pend += e.d; continue; }
          flush();
          if (e.k === "a") { full = ""; ui.attempt && ui.attempt(e.i); }
          else if (e.k === "r") ui.request && ui.request(e.info || { url: e.url, body: e.body, shape: e.shape });
        }
        flush();
      },
    });
  }

  // ---- persistence (chrome.storage.local) ----
  async function list(feature) {
    try {
      const all = (await chrome.storage.local.get(KEY))[KEY] || [];
      return feature ? all.filter((t) => t.feature === feature) : all;
    } catch (_) { return []; }
  }
  async function save(trace) {
    try {
      const all = (await chrome.storage.local.get(KEY))[KEY] || [];
      all.unshift(trace);
      await chrome.storage.local.set({ [KEY]: all.slice(0, MAX) });
    } catch (_) {}
    return trace;
  }
  async function clear() { try { await chrome.storage.local.remove(KEY); } catch (_) {} }

  function describe(t) {
    const when = new Date(t.createdAt).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const tag = t.result ? (t.result.ok ? (t.result.retried ? "✓ after retry" : "✓") : "✗") : "…";
    return `${when} · ${t.model} · ${tag} · ${(t.label || "").slice(0, 60)}`;
  }

  const api = { recorder, play, createPlayer, timeline, list, save, clear, describe, slimResult, SPEEDS: [0.5, 1, 2, 4, 5] };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_TRACE = api;
})(typeof self !== "undefined" ? self : this);
