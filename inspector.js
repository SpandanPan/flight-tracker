// Shared UI: two boxes side by side, "Sent to the model" (the exact request JSON, key hidden) and
// "Streaming response" (filling in chunk by chunk), plus replay controls: recording picker, 0.5x-5x,
// play/pause, a timeline you can drag to any moment, and "Skip waits" for long silences.
// Used by Ask Wingspan, Your flying year and the Benchmark page, both live and in replay.
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Light JSON highlighting for the request box
  function highlight(json) {
    return esc(json).replace(/(&quot;(?:[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)/gi, (m, str, colon, lit, num) => {
      if (str) return colon ? `<span class="j-key">${str}</span>${colon}` : `<span class="j-str">${str}</span>`;
      if (lit) return `<span class="j-lit">${lit}</span>`;
      return `<span class="j-num">${num}</span>`;
    });
  }

  function speedLabel(s) { return `${s}×`; }

  function create(container, opts = {}) {
    const speeds = (self.FT_TRACE && self.FT_TRACE.SPEEDS) || [0.5, 1, 2, 4, 5];
    let speed = 1;
    try { speed = +localStorage.getItem("ft_replay_speed") || 1; } catch (_) {}
    if (!speeds.includes(speed)) speed = 1;
    container.classList.add("insp");
    container.innerHTML = `
      <div class="insp-bar">
        <div class="insp-title">${esc(opts.title || "Request and response")}</div>
        <div class="replay">
          <select class="rp-sel" aria-label="Recording to replay"><option value="">No recordings yet</option></select>
          <div class="seg rp-speed" role="group" aria-label="Replay speed">${speeds.map((s) => `<button type="button" data-s="${s}" class="${s === speed ? "on" : ""}">${speedLabel(s)}</button>`).join("")}</div>
          <button class="btn ghost small rp-play" type="button" disabled>▶ Replay</button>
        </div>
      </div>
      <div class="rp-timeline" hidden>
        <button class="rp-pp" type="button" title="Play / pause (space)">▶</button>
        <div class="rp-track">
          <div class="rp-marks"></div>
          <input class="rp-range" type="range" min="0" max="1000" step="1" value="0" aria-label="Replay position: drag to jump to any moment" />
        </div>
        <span class="rp-time">0:00 / 0:00</span>
        <label class="rp-skip" title="Play any silence longer than 2.5 s (e.g. waiting for the first token) in under a second"><input type="checkbox" class="rp-skipchk" /> Skip waits</label>
        <button class="rp-stop" type="button" title="Stop replay">■</button>
      </div>
      <div class="insp-grid">
        <div class="insp-box">
          <div class="insp-h"><span class="arrow">→</span> Sent to <b class="insp-model">the model</b> <span class="insp-url muted"></span></div>
          <pre class="insp-req"><span class="muted">The request appears here when a call starts.</span></pre>
        </div>
        <div class="insp-box">
          <div class="insp-h"><span class="arrow in">←</span> Streaming response <span class="insp-count muted"></span></div>
          <pre class="insp-res"><span class="muted">The reply streams in here.</span></pre>
        </div>
      </div>`;
    const $ = (sel) => container.querySelector(sel);
    const reqEl = $(".insp-req"), resEl = $(".insp-res"), countEl = $(".insp-count");
    const range = $(".rp-range"), timeEl = $(".rp-time"), ppBtn = $(".rp-pp"), tlEl = $(".rp-timeline");
    let traces = [], onReplay = null, onStop = null, playing = false, chars = 0;
    let player = null, playerTrace = null, dragging = false, wasPaused = false, duration = 0;
    let skipWaits = false;
    try { skipWaits = localStorage.getItem("ft_replay_skip") === "1"; } catch (_) {}
    $(".rp-skipchk").checked = skipWaits;

    const fmt = (ms) => { const s = Math.max(0, Math.round(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
    const selected = () => traces.find((x) => x.id === $(".rp-sel").value) || traces[0];

    // timeline for the selected recording (before a replay starts) or for the running player
    function showTimeline(t) {
      if (!t || !self.FT_TRACE) { tlEl.hidden = true; return; }
      const tl = self.FT_TRACE.timeline(t.events || [], t.durationMs, skipWaits);
      duration = tl.duration;
      tlEl.hidden = false;
      range.max = String(Math.max(1, Math.round(duration)));
      if (!player) { range.value = "0"; paintProgress(0); timeEl.textContent = timeLabel(0, tl.recorded, tl.skipped); ppBtn.textContent = "▶"; }
      drawMarks(t, tl);
    }
    function timeLabel(rec, total, skipped) {
      return `${fmt(rec)} / ${fmt(total)}${skipped > 1500 ? ` · ${fmt(skipped)} of waiting skipped` : ""}`;
    }
    function paintProgress(v) { range.style.setProperty("--p", `${duration ? (100 * v) / duration : 0}%`); }
    // ticks on the track: request sent, first token, retry
    function drawMarks(t, tl) {
      const ev = t.events || [];
      const marks = [];
      const firstText = ev.find((e) => e.k === "t" || e.ev === "delta");
      if (firstText) marks.push({ at: tl.toM(firstText.t), cls: "tok", title: `first token at ${fmt(firstText.t)}` });
      ev.forEach((e) => { if ((e.k === "a" && e.i > 0) || (e.ev === "attempt" && e.d && e.d.i > 0)) marks.push({ at: tl.toM(e.t), cls: "retry", title: `retry at ${fmt(e.t)}` }); });
      ev.forEach((e) => { if (e.ev === "task_start") marks.push({ at: tl.toM(e.t), cls: "task", title: `${e.d.model} · ${e.d.task}` }); });
      $(".rp-marks").innerHTML = marks.map((m) => `<i class="${m.cls}" style="left:${duration ? (100 * m.at) / duration : 0}%" title="${esc(m.title)}"></i>`).join("");
    }

    function onTick(p) {
      if (!dragging) { range.value = String(Math.round(p.pos)); paintProgress(p.pos); }
      timeEl.textContent = timeLabel(p.recordedMs, p.recordedTotal, p.skipped);
      ppBtn.textContent = p.ended || p.paused ? "▶" : "❚❚";
      $(".rp-play").textContent = p.ended ? "↺ Replay again" : p.paused ? "▶ Resume" : "❚❚ Pause";
    }
    function startReplay(startAt = 0) {
      const t = selected();
      if (t && onReplay) onReplay(t, speed, { startAt });
    }

    $(".rp-speed").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      speed = +b.dataset.s;
      container.querySelectorAll(".rp-speed button").forEach((x) => x.classList.toggle("on", x === b));
      try { localStorage.setItem("ft_replay_speed", String(speed)); } catch (_) {}
      if (player) player.setSpeed(speed);
    });
    const togglePlay = () => {
      if (!player) return startReplay(0);
      const p = player.info();
      if (p.ended) player.restart(); else if (p.paused) player.resume(); else player.pause();
    };
    $(".rp-play").addEventListener("click", togglePlay);
    ppBtn.addEventListener("click", togglePlay);
    $(".rp-stop").addEventListener("click", () => onStop && onStop());
    $(".rp-sel").addEventListener("change", () => { if (player && onStop) onStop(); showTimeline(selected()); });

    // drag to any moment
    range.addEventListener("pointerdown", () => { dragging = true; if (player) { wasPaused = player.paused; player.pause(); } });
    range.addEventListener("input", () => {
      const v = +range.value;
      paintProgress(v);
      if (player) player.seek(v);
      else startReplay(v);
    });
    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      if (player && !wasPaused && !player.ended) player.resume();
    };
    range.addEventListener("pointerup", endDrag);
    range.addEventListener("change", endDrag);
    // keyboard: space play/pause, arrows ±5 s (when the timeline has focus)
    tlEl.addEventListener("keydown", (e) => {
      if (e.key === " ") { e.preventDefault(); togglePlay(); }
    });

    $(".rp-skipchk").addEventListener("change", () => {
      skipWaits = $(".rp-skipchk").checked;
      try { localStorage.setItem("ft_replay_skip", skipWaits ? "1" : "0"); } catch (_) {}
      const t = player ? playerTrace : selected();
      if (player && t) {
        // carry on from the same recorded moment on the new timeline
        const p = player.info();
        const tl = self.FT_TRACE.timeline(t.events || [], t.durationMs, skipWaits);
        onReplay && onReplay(t, speed, { startAt: tl.toM(p.recordedMs), paused: p.paused || p.ended });
      } else showTimeline(t);
    });

    const api = {
      get speed() { return speed; },
      reset(note) {
        chars = 0;
        reqEl.innerHTML = `<span class="muted">${esc(note || "Waiting for the request…")}</span>`;
        resEl.textContent = "";
        countEl.textContent = "";
      },
      request(info) {
        $(".insp-model").textContent = info.model || (info.provider === "claude" ? "Claude" : "Gemini");
        $(".insp-url").textContent = `POST ${String(info.url || "").replace(/^https:\/\//, "").replace(/\?.*$/, "")}`;
        const shown = { headers: info.headers, body: info.body };
        reqEl.innerHTML = highlight(JSON.stringify(info.headers ? shown : info.body, null, 2));
        reqEl.scrollTop = 0;
      },
      attempt(i) {
        if (i > 0) {
          resEl.textContent += `\n\n── attempt ${i + 1}: validation failed, retrying with the errors ──\n`;
          countEl.textContent = "· retry";
        }
      },
      text(d) {
        chars += d.length;
        resEl.textContent += d;
        resEl.scrollTop = resEl.scrollHeight;
        countEl.textContent = `· ${chars.toLocaleString()} chars`;
      },
      done(res) {
        if (!res) return;
        const tag = res.ok ? (res.retried ? "✓ valid after 1 retry" : "✓ valid") : "✗ invalid";
        countEl.textContent = `· ${chars.toLocaleString()} chars · ${tag}`;
      },
      // options to pass to FT_TRACE.play / createPlayer so the timeline follows the replay
      playerOpts(extra = {}) { return { skipWaits, onTick, ...extra }; },
      get skipWaits() { return skipWaits; },
      attach(p, trace, opts = {}) {
        player = p; playerTrace = trace;
        showTimeline(trace);
        playing = true;
        container.classList.add("replaying");
        $(".rp-stop").hidden = false;
        if (opts.paused) p.pause();
        onTick(p.info());
      },
      detach() {
        player = null; playerTrace = null; playing = false;
        container.classList.remove("replaying");
        $(".rp-play").textContent = "▶ Replay";
        $(".rp-play").disabled = !traces.length;
        showTimeline(selected());
      },
      onStop(fn) { onStop = fn; },
      setTraces(list) {
        traces = list || [];
        const sel = $(".rp-sel");
        const keep = sel.value;
        sel.innerHTML = traces.length ? traces.map((t) => `<option value="${esc(t.id)}">${esc(self.FT_TRACE.describe(t))}</option>`).join("") : `<option value="">No recordings yet</option>`;
        if (traces.some((t) => t.id === keep)) sel.value = keep;
        $(".rp-play").disabled = !traces.length && !playing;
        if (!player) showTimeline(selected());
      },
      select(id) { $(".rp-sel").value = id; if (!player) showTimeline(selected()); },
      onReplay(fn) { onReplay = fn; },
      setBusy(on) {
        $(".rp-play").disabled = on || !traces.length; $(".rp-sel").disabled = on;
        range.disabled = on; ppBtn.disabled = on;
      },
    };
    return api;
  }

  self.FT_INSPECTOR = { create, highlight };
})();
