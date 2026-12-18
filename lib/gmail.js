// Gmail API access (read-only) via chrome.identity.launchWebAuthFlow.
// Uses an OAuth "Web application" client whose redirect URI is chrome.identity.getRedirectURL().
(function (root) {
  const SCOPE = "https://www.googleapis.com/auth/gmail.readonly";
  const API = "https://gmail.googleapis.com/gmail/v1/users/me";

  async function getStored(keys) { return chrome.storage.local.get(keys); }

  // Chrome allows only one launchWebAuthFlow at a time, so every caller shares one in-flight sign-in.
  let inflight = null;
  function getToken(opts) {
    if (!inflight) inflight = getTokenInner(opts).finally(() => { inflight = null; });
    return inflight;
  }

  async function getTokenInner({ clientId, email, interactive }) {
    const { ft_token } = await getStored("ft_token");
    if (ft_token && ft_token.exp > Date.now() + 60000 && ft_token.clientId === clientId) return ft_token.access;
    if (!clientId) throw new Error("Add your Google OAuth Client ID in Settings first.");
    const params = new URLSearchParams({
      client_id: clientId,
      response_type: "token",
      redirect_uri: chrome.identity.getRedirectURL(),
      scope: SCOPE,
      include_granted_scopes: "true",
    });
    if (email) params.set("login_hint", email);
    if (!interactive) params.set("prompt", "none");
    let redirect;
    try {
      redirect = await chrome.identity.launchWebAuthFlow({
        url: `https://accounts.google.com/o/oauth2/v2/auth?${params}`,
        interactive: !!interactive,
        // silent attempts must give up quickly instead of blocking the interactive one
        ...(interactive ? {} : { abortOnLoadForNonInteractive: true, timeoutMsForNonInteractive: 4000 }),
      });
    } catch (e) {
      const msg = String(e?.message || e);
      if (/one web auth flow/i.test(msg)) throw new Error("A Google sign-in window is already open. Finish or close it, then click Sync again.");
      if (/did not approve|user cancel|closed/i.test(msg)) throw new Error("Google sign-in was closed before finishing. Click Sync to try again.");
      throw e;
    }
    if (!redirect) throw new Error("Google sign-in returned nothing.");
    const frag = new URLSearchParams(new URL(redirect).hash.slice(1));
    if (frag.get("error")) throw new Error(`Google sign-in failed: ${frag.get("error")}`);
    const access = frag.get("access_token");
    if (!access) throw new Error("Google sign-in returned no token.");
    const exp = Date.now() + (+frag.get("expires_in") || 3600) * 1000;
    await chrome.storage.local.set({ ft_token: { access, exp, clientId } });
    return access;
  }

  async function signOut() {
    const { ft_token } = await getStored("ft_token");
    if (ft_token?.access) {
      try { await fetch(`https://oauth2.googleapis.com/revoke?token=${ft_token.access}`, { method: "POST" }); } catch (_) {}
    }
    await chrome.storage.local.remove("ft_token");
  }

  // ---- rate limiting ----
  // Gmail meters each user per minute. Requests are spaced out (~8/sec) and, when Google says the
  // quota is hit, every worker pauses together and retries with growing back-off.
  const MIN_GAP_MS = 125;
  let nextSlot = 0, pausedUntil = 0;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function throttle() {
    const now = Date.now();
    const start = Math.max(now, nextSlot, pausedUntil);
    nextSlot = start + MIN_GAP_MS;
    if (start > now) await sleep(start - now);
  }

  async function call(path, token, attempt = 0) {
    await throttle();
    const r = await fetch(`${API}${path}`, { headers: { Authorization: `Bearer ${token}` } });
    if (r.status === 401) { await chrome.storage.local.remove("ft_token"); throw new Error("AUTH"); }
    if (!r.ok) {
      const body = await r.text();
      const rateLimited = r.status === 429 || (r.status === 403 && /quota|rate ?limit|userRateLimitExceeded|rateLimitExceeded/i.test(body));
      if ((rateLimited || r.status >= 500) && attempt < 7) {
        const wait = rateLimited ? Math.min(65000, 4000 * 2 ** attempt) : 1000 * 2 ** attempt;
        pausedUntil = Math.max(pausedUntil, Date.now() + wait);
        onRateLimit && onRateLimit(wait);
        return call(path, token, attempt + 1);
      }
      if (rateLimited) throw new Error("RATE");
      throw new Error(`Gmail API ${r.status}: ${body.slice(0, 200)}`);
    }
    return r.json();
  }
  let onRateLimit = null;

  async function profile(token) { return call("/profile", token); }

  async function listIds(q, token) {
    const ids = [];
    let pageToken = "";
    do {
      const p = new URLSearchParams({ q, maxResults: "500" });
      if (pageToken) p.set("pageToken", pageToken);
      const res = await call(`/messages?${p}`, token);
      for (const m of res.messages || []) ids.push(m.id);
      pageToken = res.nextPageToken || "";
    } while (pageToken && ids.length < 5000);
    return ids;
  }

  function b64(data) {
    const bin = atob(data.replace(/-/g, "+").replace(/_/g, "/"));
    const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
    return new TextDecoder("utf-8").decode(bytes);
  }

  function htmlToText(html) {
    const doc = new DOMParser().parseFromString(html, "text/html");
    doc.querySelectorAll("style,script,head,title").forEach((n) => n.remove());
    doc.querySelectorAll("br").forEach((n) => n.replaceWith("\n"));
    doc.querySelectorAll("td,th").forEach((n) => n.append(" | "));
    doc.querySelectorAll("p,div,tr,li,h1,h2,h3,h4,table").forEach((n) => n.append("\n"));
    return (doc.body?.textContent || "").replace(/[ \t]+/g, " ").replace(/\n\s*\n+/g, "\n").trim();
  }

  function walk(part, acc) {
    if (!part) return;
    if (part.body?.data) {
      if (part.mimeType === "text/html") acc.html.push(b64(part.body.data));
      else if (part.mimeType === "text/plain") acc.plain.push(b64(part.body.data));
    }
    (part.parts || []).forEach((p) => walk(p, acc));
  }

  async function getMessage(id, token) {
    const m = await call(`/messages/${id}?format=full`, token);
    const h = Object.fromEntries((m.payload?.headers || []).map((x) => [x.name.toLowerCase(), x.value]));
    const acc = { html: [], plain: [] };
    walk(m.payload, acc);
    let text = acc.html.length ? acc.html.map(htmlToText).join("\n") : acc.plain.join("\n");
    if (text.length < 80 && acc.plain.length) text += "\n" + acc.plain.join("\n");
    return {
      id: m.id,
      threadId: m.threadId,
      subject: h.subject || "",
      from: h.from || "",
      date: +m.internalDate,
      text: text.slice(0, 40000),
    };
  }

  // Runs fn over items with limited concurrency, reporting progress. Failed items come back as null.
  async function pool(items, n, fn, onProgress) {
    let i = 0, done = 0;
    const out = [];
    const worker = async () => {
      while (i < items.length) {
        const idx = i++;
        try { out[idx] = await fn(items[idx]); } catch (e) { if (e.message === "AUTH") throw e; out[idx] = null; }
        onProgress && onProgress(++done, items.length, out[idx]);
      }
    };
    await Promise.all(Array.from({ length: Math.min(n, items.length) }, worker));
    return out;
  }

  root.FT_GMAIL = { setRateLimitListener: (f) => { onRateLimit = f; }, getToken, signOut, profile, listIds, getMessage, pool, redirectUrl: () => chrome.identity.getRedirectURL() };
})(self);
