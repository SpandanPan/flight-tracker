// Reads the few NON-secret settings the extension itself needs from the .env file in the extension folder
// (Gmail sign-in and where the Python server is). API keys are read only by the Python server:
// anything not on the allow-list below is dropped here and never reaches the browser.
(function (root) {
  const ALLOWED = ["GOOGLE_OAUTH_CLIENT_ID", "GMAIL_ACCOUNT", "WINGSPAN_SERVER", "DEFAULT_PROVIDER"];

  function parseEnv(text) {
    const out = {};
    for (const raw of String(text || "").split(/\r?\n/)) {
      const line = raw.trim();
      if (!line || line.startsWith("#")) continue;
      const m = /^(?:export\s+)?([A-Za-z_][\w.\-]*)\s*=\s*(.*)$/.exec(line);
      if (!m || !ALLOWED.includes(m[1])) continue;
      let v = m[2].trim();
      if (/^(['"]).*\1$/.test(v)) v = v.slice(1, -1);
      else v = v.replace(/\s+#.*$/, "");
      out[m[1]] = v;
    }
    return out;
  }

  const DEFAULTS = { DEFAULT_PROVIDER: "gemini", WINGSPAN_SERVER: "http://127.0.0.1:8787" };

  async function loadEnv() {
    let fileVals = {}, found = false;
    try {
      const r = await fetch(chrome.runtime.getURL(".env"), { cache: "no-store" });
      if (r.ok) { fileVals = parseEnv(await r.text()); found = true; }
    } catch (_) {}
    let overrides = {};
    try { overrides = (await chrome.storage.local.get("ft_env_overrides")).ft_env_overrides || {}; } catch (_) {}
    const clean = (o) => Object.fromEntries(Object.entries(o).filter(([k, v]) => ALLOWED.includes(k) && v !== "" && v != null));
    const env = { ...DEFAULTS, ...clean(fileVals), ...clean(overrides) };
    if (root.FT_BACKEND) root.FT_BACKEND.setUrl(env.WINGSPAN_SERVER);
    return { env, envFileFound: found, fromFile: fileVals };
  }

  const api = { parseEnv, loadEnv, DEFAULTS, ALLOWED };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_ENV = api;
})(typeof self !== "undefined" ? self : this);
