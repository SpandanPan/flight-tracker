// Benchmark page. The Python server (python/server.py, POST /bench) runs the 14 baseline tasks on Gemini
// Flash and Claude Haiku, validates every reply with Pydantic (one retry with the errors) and streams events
// here. This page only shows them: the request and the streaming reply side by side, the short table
// (success, valid-JSON rate, latency, cost) filling in task by task, and the full tables at the end.
// Each run is recorded and can be replayed at 0.5x-5x with no model calls.
(() => {
  const $ = (id) => document.getElementById(id);
  const B = self.FT_BACKEND;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const KEY = "ft_bench_runs", MAX_RUNS = 6;
  let last = null, running = false, controller = null, player = null, insp = null, health = null, tasks = [];

  try { const t = localStorage.getItem("ft_theme"); if (t) document.documentElement.dataset.theme = t; } catch (_) {}

  // ---------- recordings of whole runs ----------
  async function listRuns() { try { return (await chrome.storage.local.get(KEY))[KEY] || []; } catch (_) { return []; } }
  async function saveRun(run) {
    try { const all = await listRuns(); all.unshift(run); await chrome.storage.local.set({ [KEY]: all.slice(0, MAX_RUNS) }); } catch (_) {}
  }

  async function init() {
    insp = self.FT_INSPECTOR.create($("benchInspector"), { title: "Request and response (current task)" });
    insp.onReplay(replay);
    insp.onStop(stopReplay);
    insp.setTraces(await listRuns());
    $("runBtn").onclick = () => (running ? controller && controller.abort() : run());
    $("copyShort").onclick = () => last && navigator.clipboard.writeText(shortMarkdown(last.summary));
    $("copyMd").onclick = () => last && navigator.clipboard.writeText(last.markdown);
    $("dlMd").onclick = () => last && download("results.md", last.markdown, "text/markdown");
    $("dlCsv").onclick = () => last && download("results.csv", last.csv, "text/csv");
    $("dlJson").onclick = () => last && download("results.json", JSON.stringify({ meta: last.meta, summary: last.summary, rows: last.rows }, null, 2), "application/json");

    await self.FT_ENV.loadEnv(); // sets the server URL from .env WINGSPAN_SERVER
    try {
      health = await B.health();
      const t = await fetch(B.url() + "/tasks").then((r) => r.json());
      tasks = t.tasks;
      if (B.outdated(health.version)) banner(esc(new B.ServerOutdated(health.version).message));
      const g = health.providers.gemini, gl = health.providers.gemini_lite || { model: "gemini flash-lite", key: false }, c = health.providers.claude;
      $("geminiLabel").textContent = `${g.model}${g.key ? "" : " (no key)"}`;
      $("geminiLiteLabel").textContent = `${gl.model}${gl.key ? "" : " (no key)"}`;
      $("claudeLabel").textContent = `${c.model}${c.key ? "" : " (no key)"}`;
      $("useGemini").checked = g.key; $("useGeminiLite").checked = gl.key; $("useClaude").checked = c.key;
      $("modeSel").value = health.structured_mode === "prompt" ? "prompt" : "native";
      $("envLine").textContent = `Python server ${health.version} · Pydantic ${health.pydantic} · GEMINI_API_KEY ${g.key ? "✓" : "✗"} · ANTHROPIC_API_KEY ${c.key ? "✓" : "✗"}`;
      const ex = tasks.filter((x) => x.kind === "extract").length;
      $("taskLine").textContent = `${tasks.length} tasks per model: ${ex} booking emails to extract (ixigo, IndiGo connecting, MakeMyTrip, SmartBuy, Yatra, Air India Express, a schedule change, a hotel voucher that must be rejected, a two-PNR round trip) + ${tasks.length - ex} questions about a fixed flight history. All synthetic: invented names and PNRs.`;
      if (!g.key && !c.key) banner(`No API keys yet. Add <code>GEMINI_API_KEY</code> and/or <code>ANTHROPIC_API_KEY</code> to the <code>.env</code> file in the extension folder; the server reads it on every request. You can still replay saved runs.`);
    } catch (e) {
      $("envLine").textContent = "Python server not running";
      banner(`The Wingspan Python server isn't running at <code>${esc(B.url())}</code>. In the extension folder run <code>python python/server.py</code>, then reload this page. Saved runs can still be replayed.`);
      $("runBtn").disabled = true;
    }
    try { const s = await chrome.storage.local.get("ft_bench_last"); if (s.ft_bench_last) showFinal(s.ft_bench_last); } catch (_) {}
  }

  function banner(html) { $("serverBanner").hidden = false; $("serverBanner").innerHTML = html; }

  // ---------- one handler for live events and replayed events ----------
  function handler(mode) {
    const rows = [];
    let total = 0, t0 = performance.now(), chars = 0;
    return (ev, d) => {
      if (ev === "task_start") {
        total = d.total;
        chars = 0; t0 = performance.now();
        insp.reset(`${d.model} · ${d.task}`);
        $("liveTitle").innerHTML = `${mode}<b>${esc(d.model)}</b> · ${esc(d.task)} <span class="muted">(${d.index + 1} of ${d.total})</span>`;
        $("progressFill").style.width = `${(d.index / d.total) * 100}%`;
      } else if (ev === "request") insp.request(d);
      else if (ev === "attempt") insp.attempt(d.i);
      else if (ev === "delta") {
        chars += d.d.length;
        insp.text(d.d);
        $("liveCount").textContent = `${chars.toLocaleString()} chars · ${Math.round(performance.now() - t0)} ms`;
      } else if (ev === "task_done") {
        rows.push(d.row);
        insp.done({ ok: d.row.ok, retried: d.row.retried });
        $("progressFill").style.width = `${(rows.length / (total || rows.length)) * 100}%`;
        $("shortTable").innerHTML = B.shortHTML(d.summary, "Tasks");
        $("resultsWhen").textContent = `${rows.length} of ${total || "?"} tasks done…`;
        renderTaskTable(rows);
      } else if (ev === "skipped") {
        $("liveTitle").innerHTML = `Skipping ${esc(d.model)}: ${esc(d.reason)}`;
      } else if (ev === "done") {
        $("progressFill").style.width = "100%";
        showFinal(d, mode);
      }
    };
  }

  async function run() {
    if (player) stopReplay();
    const providers = [$("useGemini").checked && "gemini", $("useGeminiLite").checked && "gemini_lite", $("useClaude").checked && "claude"].filter(Boolean);
    if (!providers.length) { $("liveTitle").textContent = "Pick at least one model."; return; }
    running = true; controller = new AbortController();
    $("runBtn").textContent = "Stop"; $("runBtn").classList.add("stop");
    insp.setBusy(true);
    $("shortTable").innerHTML = ""; $("taskTable").innerHTML = ""; $("summaryTable").innerHTML = "";
    const started = performance.now();
    const events = [];
    const show = handler("");
    let final = null;
    try {
      await B.stream("/bench", { providers, mode: $("modeSel").value }, (ev, d) => {
        // keep everything needed to replay the run; the bulky final payload is stored once as `final`
        if (ev === "done") final = d; else events.push({ t: Math.round(performance.now() - started), ev, d });
        show(ev, d);
      }, controller.signal);
      if (final && final.rows.length) {
        const models = [...new Set(final.rows.map((r) => r.model))].join(" + ");
        const recording = { id: `${Date.now().toString(36)}`, createdAt: Date.now(), feature: "bench", model: models, label: `${final.rows.length} tasks`, result: { ok: true }, durationMs: Math.round(performance.now() - started), events, final };
        await saveRun(recording);
        insp.setTraces(await listRuns());
        insp.select(recording.id);
      }
    } catch (e) {
      $("liveTitle").textContent = e.name === "AbortError" ? "Stopped. Results so far are shown below (not saved)." : e.message;
    } finally {
      running = false; controller = null;
      $("runBtn").textContent = "Run baseline"; $("runBtn").classList.remove("stop");
      insp.setBusy(false);
    }
  }

  // ---------- replay a recorded run at 0.5x-5x, with a timeline you can drag ----------
  function stopReplay() {
    if (player) { player.stop(); player = null; }
    insp.detach();
  }

  function clearTables() { $("shortTable").innerHTML = ""; $("taskTable").innerHTML = ""; $("summaryTable").innerHTML = ""; }

  function replay(rec, speed, opts = {}) {
    if (!rec) return stopReplay();
    if (running) return;
    if (player) stopReplay();
    clearTables();
    const mode = `<span class="chip replay">Replay</span> `;
    let show = handler(mode);
    player = self.FT_TRACE.createPlayer({
      events: rec.events, durationMs: rec.durationMs, speed, ...insp.playerOpts({ startAt: opts.startAt }),
      reset() { clearTables(); insp.reset(); show = handler(mode); },
      apply(batch) {
        // merge streamed chunks so jumping ahead stays instant
        let pend = "";
        const flush = () => { if (pend) { show("delta", { d: pend }); pend = ""; } };
        for (const e of batch) { if (e.ev === "delta") pend += e.d.d; else { flush(); show(e.ev, e.d); } }
        flush();
      },
      finish() { show("done", rec.final); },
    });
    insp.attach(player, rec, opts);
  }

  // ---------- tables ----------
  function showFinal(d, mode = "") {
    last = d;
    $("shortTable").innerHTML = B.shortHTML(d.summary, "Tasks");
    $("summaryTable").innerHTML = fullHTML(d.summary);
    renderTaskTable(d.rows);
    $("resultsWhen").innerHTML = `${mode}${esc(new Date(d.meta.when.replace(/([+-]\d{2})(\d{2})$/, "$1:$2")).toLocaleString())} · validator: ${esc(d.meta.validator)} · structured mode: ${esc(d.meta.mode)}`;
    $("priceNote").textContent = d.meta.price_lines && d.meta.price_lines.length ? `Cost uses list prices per 1M tokens (USD): ${d.meta.price_lines.join("; ")}.` : "";
    $("filesLine").textContent = d.files && d.files.length ? `Also saved by the server: ${d.files.join(", ")}` : "";
    ["copyShort", "copyMd", "dlMd", "dlCsv", "dlJson"].forEach((id) => ($(id).disabled = false));
    if (!mode) try { chrome.storage.local.set({ ft_bench_last: d }); } catch (_) {}
  }

  function pct(n, d) { return d ? `${Math.round((100 * n) / d)}%` : "–"; }

  function fullHTML(S) {
    if (!S || !S.length) return "";
    return `<thead><tr><th>Model</th><th>Success</th><th>Valid JSON (1st try)</th><th>Pydantic-valid (1st try)</th><th>Pydantic-valid (after 1 retry)</th><th>Retries</th><th>Extraction</th><th>Q&amp;A</th><th>First token</th><th>Avg latency</th><th>p95</th><th>Tokens in / out</th><th>Cost</th></tr></thead><tbody>${S.map((s) => `<tr>
      <td><b>${esc(s.model)}</b></td><td class="big">${esc(s.short.success)}<span class="bar" style="width:${(100 * s.success) / s.n}%"></span></td>
      <td>${pct(s.json_first, s.n)}</td><td>${pct(s.valid_first, s.n)}</td><td>${pct(s.valid_final, s.n)}</td><td>${s.retries}</td>
      <td>${s.extract[0]}/${s.extract[1]}</td><td>${s.ask[0]}/${s.ask[1]}</td><td>${B.ms(s.ttft_avg)}</td><td>${B.ms(s.lat_avg)}</td><td>${B.ms(s.lat_p95)}</td>
      <td>${s.tok_in.toLocaleString()} / ${s.tok_out.toLocaleString()}</td><td>${B.usd(s.cost)}</td></tr>`).join("")}</tbody>`;
  }

  function renderTaskTable(rows) {
    const models = [...new Set(rows.map((r) => r.model))];
    const ids = [...new Set(rows.map((r) => r.task))];
    $("taskTable").innerHTML = `<thead><tr><th>Task</th>${models.map((m) => `<th>${esc(m)}</th>`).join("")}</tr></thead><tbody>${ids.map((id) => `<tr><td><code>${esc(id)}</code></td>${models.map((m) => {
      const r = rows.find((x) => x.task === id && x.model === m);
      if (!r) return "<td>–</td>";
      const cls = r.pass ? "cell-pass" : r.ok ? "cell-warn" : "cell-fail";
      const mark = r.pass ? "✓ pass" : r.ok ? "wrong answer" : "invalid JSON";
      const why = r.pass ? "" : `<span class="why">${esc((r.fails || []).join("; ").slice(0, 200))}</span>`;
      return `<td><span class="${cls}">${mark}</span>${r.retried ? ' <span class="chip warn">retried</span>' : ""} <span class="muted">${B.ms(r.latency_ms)}</span>${why}</td>`;
    }).join("")}</tr>`).join("")}</tbody>`;
  }

  function shortMarkdown(S) {
    const lines = ["| Model | Tasks | Success | Valid JSON (1st try → after retry) | Avg latency | Cost |", "|---|---|---|---|---|---|"];
    for (const s of S || []) lines.push(`| ${s.model} | ${s.n} | ${s.short.success} | ${s.short.valid_json} | ${s.short.latency} | ${s.short.cost} |`);
    return lines.join("\n") + "\n";
  }

  function download(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  init();
})();
