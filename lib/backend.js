// Client for the Wingspan Python server (python/server.py). The extension never talks to Gemini or Claude
// itself: it posts data to the server and shows the stream of events the server sends back.
//
//   const res = await FT_BACKEND.run("ask", { question, bookings }, { provider, signal, onAttempt, onRequest, onText });
//   res -> { ok, data, error, attempts, retried, validFirstTry, jsonFirstTry, ttftMs, latencyMs, usage, costUSD, validator, ... }
(function (root) {
  const DEFAULT_URL = "http://127.0.0.1:8787";
  const MIN_SERVER = "2.1.0"; // python/wingspan/__init__.py __version__ this extension was built against
  let base = DEFAULT_URL;

  function setUrl(u) { base = String(u || DEFAULT_URL).replace(/\/+$/, ""); }
  function url() { return base; }

  class ServerDown extends Error {
    constructor() {
      super(`The Wingspan Python server isn't running at ${base}. In the extension folder run: python python/server.py`);
      this.name = "ServerDown";
    }
  }

  async function getJSON(path, init) {
    let r;
    try { r = await fetch(base + path, { cache: "no-store", ...init }); } catch (_) { throw new ServerDown(); }
    if (!r.ok) throw new Error(`Server ${r.status}: ${(await r.text()).slice(0, 200)}`);
    return r.json();
  }
  const health = () => getJSON("/health");

  const vnum = (v) => String(v || "0").split(".").map((x) => parseInt(x, 10) || 0);
  function outdated(v) {
    const a = vnum(v), b = vnum(MIN_SERVER);
    for (let i = 0; i < 3; i++) if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0);
    return false;
  }
  class ServerOutdated extends Error {
    constructor(v) {
      super(`The Python server that's running is version ${v}, but this extension needs ${MIN_SERVER} or newer. Stop it (Ctrl+C in its terminal) and start it again: python python/server.py`);
      this.name = "ServerOutdated";
    }
  }
  // Checked before each AI call (cached for 20 s), so an old server process left running is caught.
  let checked = { at: 0, url: "" };
  async function ensureServer() {
    if (Date.now() - checked.at < 20000 && checked.url === base) return;
    const h = await health();
    if (outdated(h.version)) throw new ServerOutdated(h.version);
    checked = { at: Date.now(), url: base };
  }
  const calls = () => getJSON("/calls");
  const clearCalls = () => getJSON("/calls", { method: "DELETE" });

  // POST body, read text/event-stream, call onEvent(name, data) per event.
  async function stream(path, body, onEvent, signal) {
    await ensureServer();
    let r;
    try {
      r = await fetch(base + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal });
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new ServerDown();
    }
    if (!r.ok) throw new Error(`Server ${r.status}: ${(await r.text()).slice(0, 300)}`);
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        let ev = "message", data = "";
        for (const line of chunk.split("\n")) {
          if (line.startsWith("event:")) ev = line.slice(6).trim();
          else if (line.startsWith("data:")) data += line.slice(5).trimStart();
        }
        if (data) onEvent(ev, JSON.parse(data));
      }
    }
  }

  // snake_case result from Python -> the shape the UI uses
  function camel(res) {
    if (!res) return res;
    return {
      ok: res.ok, data: res.data, error: res.error, stopped: res.stopped, callFailed: res.call_failed, retried: res.retried,
      validFirstTry: res.valid_first_try, jsonFirstTry: res.json_first_try, ttftMs: res.ttft_ms, latencyMs: res.latency_ms,
      usage: res.usage, costUSD: res.cost_usd, validator: res.validator, thoughtTokens: res.thought_tokens, truncated: res.truncated,
      provider: res.provider, model: res.model,
      attempts: (res.attempts || []).map((a) => ({ valid: a.valid, validJSON: a.valid_json, errors: a.errors, ttftMs: a.ttft_ms, totalMs: a.total_ms })),
    };
  }

  // One AI feature call: "ask" | "wrapped" | "extract".
  async function run(feature, payload, h = {}) {
    let result = null, full = "";
    await stream(`/ai/${feature}`, { provider: h.provider, ...payload }, (ev, d) => {
      if (ev === "start") h.onStart && h.onStart(d);
      else if (ev === "request") h.onRequest && h.onRequest(d);
      else if (ev === "attempt") { full = ""; h.onAttempt && h.onAttempt(d.i); }
      else if (ev === "delta") { full += d.d; h.onText && h.onText(d.d, full); }
      else if (ev === "done") result = camel(d);
    }, h.signal);
    if (!result) throw new Error("The server closed the stream before finishing.");
    return result;
  }

  // ---- formatting helpers shared by the pages ----
  const ms = (v) => (v == null ? "–" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);
  const usd = (v) => (v == null ? "n/a" : v < 0.01 ? `$${v.toFixed(5)}` : `$${v.toFixed(4)}`);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // The short table (success, valid-JSON rate, latency, cost) from the server's summary.
  function shortHTML(summary, countLabel = "Tasks") {
    if (!summary || !summary.length) return "";
    return `<thead><tr><th>Model</th><th>${esc(countLabel)}</th><th>Success</th><th>Valid JSON (1st try → after retry)</th><th>Avg latency</th><th>Cost</th></tr></thead><tbody>${summary
      .map((s) => `<tr><td><b>${esc(s.model)}</b></td><td>${s.n}</td><td class="big">${esc(s.short.success)}</td><td>${esc(s.short.valid_json)}</td><td>${esc(s.short.latency)}</td><td>${esc(s.short.cost)}</td></tr>`)
      .join("")}</tbody>`;
  }

  // Reads a string field out of JSON that is still streaming in, e.g. {"answer": "You flew 11 ti
  function partialString(text, key) {
    const m = new RegExp(`"${key}"\\s*:\\s*"`).exec(text || "");
    if (!m) return null;
    let out = "", i = m.index + m[0].length;
    while (i < text.length) {
      const c = text[i];
      if (c === '"') return out;
      if (c === "\\") {
        const n = text[i + 1];
        if (n === undefined) break;
        if (n === "u") {
          const hex = text.slice(i + 2, i + 6);
          if (hex.length < 4) break;
          out += String.fromCharCode(parseInt(hex, 16)); i += 6; continue;
        }
        out += { n: "\n", t: "\t", r: "", b: "", f: "" }[n] ?? n; i += 2; continue;
      }
      out += c; i++;
    }
    return out;
  }

  const api = { setUrl, url, health, outdated, MIN_SERVER, ServerOutdated, calls, clearCalls, stream, run, camel, ms, usd, shortHTML, partialString, ServerDown, DEFAULT_URL };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_BACKEND = api;
})(typeof self !== "undefined" ? self : this);
