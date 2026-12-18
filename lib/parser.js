// Flight-email parser: turns raw Gmail messages into de-duplicated bookings.
// Pure functions, no Chrome APIs, so it can be unit-tested with Node.
(function (root) {
  const REF = typeof module !== "undefined" && module.exports ? require("./airports.js") : root.FT_AIRPORTS;
  const { AIRPORTS, AIRLINES, CITY_TO_IATA } = REF;

  const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
  const MON_RE = "(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*";

  // ---------- platform detection ----------
  const PLATFORMS = [
    [/smartbuy|reward360/i, "HDFC SmartBuy", "ota"],
    [/ixigo/i, "ixigo", "ota"],
    [/makemytrip|mmt/i, "MakeMyTrip", "ota"],
    [/goibibo/i, "Goibibo", "ota"],
    [/cleartrip/i, "Cleartrip", "ota"],
    [/easemytrip/i, "EaseMyTrip", "ota"],
    [/yatra/i, "Yatra", "ota"],
    [/paytm/i, "Paytm", "ota"],
    [/amazon/i, "Amazon", "ota"],
    [/booking\.com/i, "Booking.com", "ota"],
    [/expedia/i, "Expedia", "ota"],
    [/skyscanner/i, "Skyscanner", "ota"],
    [/airasia\.com/i, "AirAsia MOVE", "ota"],
    [/goindigo/i, "IndiGo", "airline"],
    [/airindiaexpress/i, "Air India Express", "airline"],
    [/airindia/i, "Air India", "airline"],
    [/akasaair/i, "Akasa Air", "airline"],
    [/spicejet/i, "SpiceJet", "airline"],
    [/vistara/i, "Vistara", "airline"],
    [/emirates/i, "Emirates", "airline"],
    [/qatarairways/i, "Qatar Airways", "airline"],
    [/singaporeair/i, "Singapore Airlines", "airline"],
  ];

  function detectPlatform(from, text) {
    for (const [re, name, type] of PLATFORMS) {
      if (re.test(from || "")) {
        if (name === "HDFC SmartBuy") {
          const via = /booking (?:via|through(?: our booking partner)?)\s+([A-Za-z]+)/i.exec(text || "");
          return { name: via ? `SmartBuy · ${cap(via[1])}` : name, type };
        }
        return { name, type };
      }
    }
    const dom = /@([\w.-]+)/.exec(from || "");
    return { name: dom ? dom[1] : "Unknown", type: "unknown" };
  }
  const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();

  // ---------- classification ----------
  function classify(subject) {
    const s = subject || "";
    if (/hotel|homestay|property|cab |cab$|bus |train|holiday package|visa/i.test(s)) return "other";
    if (/cancel/i.test(s)) return "cancel";
    if (/refund/i.test(s)) return "refund";
    if (/boarding pass|check-?in|seat|gate information|web check|upcoming flight|travel information|flight status|reminder|baggage|delay/i.test(s)) return "evidence";
    if (/invoice|receipt/i.test(s)) return "invoice";
    if (/itinerary|e-?ticket|ticket|booking.*(confirm|success)|flight booking|confirm/i.test(s)) return "booking";
    return "other";
  }

  // ---------- text helpers ----------
  function normalize(t) {
    return (t || "")
      .replace(/[‘’‛′`]/g, "'")
      .replace(/[–—]/g, "-")
      .replace(/[|\t* ​]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  const isAirport = (c) => Object.prototype.hasOwnProperty.call(AIRPORTS, c);
  const isAirline = (c) => Object.prototype.hasOwnProperty.call(AIRLINES, c);

  function cityToIata(name) {
    if (!name) return null;
    let n = name.toLowerCase().replace(/\(.*?\)/g, "").replace(/[^a-z .]/g, " ").replace(/\s+/g, " ").trim();
    if (CITY_TO_IATA[n]) return CITY_TO_IATA[n];
    // try trailing words ("Mr Kolkata" -> "kolkata"), then leading words
    const w = n.split(" ");
    for (let i = 1; i < w.length; i++) { const k = w.slice(i).join(" "); if (CITY_TO_IATA[k]) return CITY_TO_IATA[k]; }
    for (let i = w.length - 1; i > 0; i--) { const k = w.slice(0, i).join(" "); if (CITY_TO_IATA[k]) return CITY_TO_IATA[k]; }
    return null;
  }

  const pad = (n) => String(n).padStart(2, "0");
  const iso = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;

  // Finds a date in `s`. Prefers dates with an explicit year; otherwise infers year from refMs.
  function findDate(s, refMs) {
    let m = new RegExp(`(?<![\\d:.])\\b(\\d{1,2})\\s*-?\\s*${MON_RE}\\s*-?\\s*[,']?\\s*'?(\\d{4}|\\d{2}(?!\\s*\\d))\\b`, "i").exec(s);
    if (m) {
      let y = +m[3]; if (y < 100) y += 2000;
      const d = +m[1];
      if (d >= 1 && d <= 31 && y >= 2015 && y <= 2040) return { iso: iso(y, MONTHS[m[2].toLowerCase()], d), idx: m.index };
    }
    m = new RegExp(`\\b${MON_RE}\\s+(\\d{1,2}),?\\s+(\\d{4})\\b`, "i").exec(s); // "Oct 28, 2026"
    if (m) return { iso: iso(+m[3], MONTHS[m[1].toLowerCase()], +m[2]), idx: m.index };
    m = new RegExp(`\\b(\\d{1,2})\\s+${MON_RE}\\b`, "i").exec(s);
    if (m && refMs) {
      const ref = new Date(refMs);
      const mon = MONTHS[m[2].toLowerCase()], d = +m[1];
      let y = ref.getUTCFullYear();
      if (Date.UTC(y, mon, d) < refMs - 45 * 864e5) y += 1; // travel is after booking
      return { iso: iso(y, mon, d), idx: m.index, inferred: true };
    }
    return null;
  }

  // ---------- segment extraction ----------
  // Style A (IndiGo itinerary): "23 Aug 26 Kolkata 17:05 6E 417 ( A320) 16:05 Raipur 18:30"
  function segmentsCityStyle(t) {
    const re = new RegExp(
      `(\\d{1,2} ${MON_RE} \\d{2,4})\\s+([A-Za-z][A-Za-z .]{1,40}?)\\s*(?:\\(T ?\\w{1,3}\\)\\s*)?(\\d{1,2}:\\d{2})\\s+([A-Z0-9]{2})\\s?-?\\s?(\\d{1,4})\\s*(?:\\(\\s*[\\w-]{2,8}\\s*\\))?\\s*(?:\\d{1,2}:\\d{2}\\s+)?([A-Za-z][A-Za-z .]{1,40}?)\\s*(?:\\(T ?\\w{1,3}\\)\\s*)?(\\d{1,2}:\\d{2})`,
      "g"
    );
    const out = [];
    let m;
    while ((m = re.exec(t))) {
      // groups: 1 date, 2 month, 3 from-city, 4 dep time, 5 airline, 6 number, 7 to-city, 8 arr time
      const code = m[5];
      if (!isAirline(code)) continue;
      const from = cityToIata(m[3]), to = cityToIata(m[7]);
      const dt = findDate(m[1]);
      if (from && to && from !== to && dt) out.push({ airlineCode: code, flight: `${code} ${m[6]}`, from, to, date: dt.iso, depTime: m[4] });
    }
    return out;
  }

  let CITY_RE = null;
  function citiesInOrder(text) {
    if (!CITY_RE) {
      const names = Object.keys(CITY_TO_IATA).sort((a, b) => b.length - a.length).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
      CITY_RE = new RegExp(`(?:^|[^A-Za-z])(${names.join("|")})(?=[^A-Za-z]|$)`, "gi");
    }
    const out = [];
    CITY_RE.lastIndex = 0;
    let m;
    while ((m = CITY_RE.exec(text))) { const c = CITY_TO_IATA[m[1].toLowerCase()]; if (c && !out.includes(c)) out.push(c); }
    return out;
  }

  // Style B (OTAs, airline e-tickets): "QP-1266 Bengaluru BLR 21:55 WED, 28 OCT '26 ... Kolkata CCU 00:20"
  function segmentsIataStyle(t, refMs) {
    const codeRe = /\b([A-Z0-9]{2})\s?-?\s?(\d{2,4})\b/g;
    const hits = [];
    let m;
    while ((m = codeRe.exec(t))) {
      if (!isAirline(m[1]) || /^\d+$/.test(m[1])) continue;
      // skip things like "6E 2026" that are years, or numbers glued to more digits
      if (/^(19|20)\d\d$/.test(m[2]) && !/[-\s]/.test(t[m.index + 2])) continue;
      hits.push({ idx: m.index, end: m.index + m[0].length, code: m[1], num: m[2] });
    }
    const out = [];
    for (let i = 0; i < hits.length; i++) {
      const h = hits[i];
      const stop = Math.min(i + 1 < hits.length ? hits[i + 1].idx : t.length, h.end + 450);
      const win = t.slice(h.end, stop);
      const codes = [];
      const ap = /\b([A-Z]{3})\b/g;
      let a;
      while ((a = ap.exec(win))) if (isAirport(a[1]) && !codes.includes(a[1])) codes.push(a[1]);
      if (codes.length < 2) {
        // fallback: city names in order (Yatra: "Guwahati Wed, 18 Nov, 2026 | 21:35 | Kolkata ...")
        for (const c of citiesInOrder(win.slice(0, 260))) if (!codes.includes(c)) codes.push(c);
      }
      if (codes.length < 2) continue;
      let dt = findDate(win, refMs) || findDate(t.slice(Math.max(0, h.idx - 300), h.idx), refMs);
      if (!dt) continue;
      const tm = /\b(\d{1,2}:\d{2})\b/.exec(win);
      out.push({ airlineCode: h.code, flight: `${h.code} ${h.num}`, from: codes[0], to: codes[1], date: dt.iso, depTime: tm ? tm[1] : "" });
    }
    return out;
  }

  // Style C (airline notification subjects/bodies): "flight QP 1561 dated 03 Sep 2026: BLR-CCU",
  // "QP 1561 with PNR X from Bengaluru (Terminal 1) to Kolkata on 03 Sep 2026"
  function segmentsNotification(subject, t, refMs) {
    const all = `${subject} . ${t}`;
    const fm = /\b([A-Z0-9]{2})\s?-?\s?(\d{2,4})\b/g;
    let m;
    while ((m = fm.exec(all))) {
      if (!isAirline(m[1]) || /^\d+$/.test(m[1])) continue;
      const tail = all.slice(m.index, m.index + 260);
      const dt = findDate(tail, refMs);
      let from = null, to = null;
      const pair = /\b([A-Z]{3})\s?-\s?([A-Z]{3})\b/.exec(tail);
      if (pair && isAirport(pair[1]) && isAirport(pair[2])) { from = pair[1]; to = pair[2]; }
      if (!from) {
        const fc = /\bfrom\s+([A-Z]{3})\s*(?:\([^)]*\))?\s+to\s+([A-Z]{3})\b/.exec(tail);
        if (fc && isAirport(fc[1]) && isAirport(fc[2])) { from = fc[1]; to = fc[2]; }
      }
      if (!from) {
        const ft = /\bfrom\s+([A-Za-z .]{2,40}?)\s*(?:\([^)]*\))?\s+to\s+([A-Za-z .]{2,40}?)\s*(?:\([^)]*\))?\s+(?:on|dated|,|\.)/i.exec(tail);
        if (ft) { from = cityToIata(ft[1]); to = cityToIata(ft[2]); }
      }
      const tm = /\b(\d{2}):?(\d{2})\s*-\s*\d{2}:?\d{2}\b/.exec(tail);
      if (from && to && from !== to && dt) return [{ airlineCode: m[1], flight: `${m[1]} ${m[2]}`, from, to, date: dt.iso, depTime: tm ? `${tm[1]}:${tm[2]}` : "" }];
    }
    return [];
  }

  // Style D (IndiGo schedule-change notices): "6E-2356/ 837, on 28 Jun, SXR-DEL(T1)/DEL-BLR(T1) 1115-1435 /1700-1955"
  function segmentsRevised(t, refMs) {
    const re = /\b([A-Z0-9]{2})\s?-?\s?(\d{1,4})((?:\s*\/\s*\d{1,4})*)\s*,?\s*on\s+(\d{1,2}\s+[A-Za-z]{3,9}(?:,?\s+\d{2,4})?)\s*,?\s*((?:[A-Z]{3}\s*-\s*[A-Z]{3}(?:\s*\(\s*T?\s*\w{1,3}\s*\))?\s*\/?\s*)+)([\d\s\/-]{0,40})/g;
    const out = [];
    let m;
    while ((m = re.exec(t))) {
      if (!isAirline(m[1]) || /^\d+$/.test(m[1])) continue;
      const nums = [m[2], ...m[3].split("/").map((x) => x.trim()).filter(Boolean)];
      const legs = [...m[5].matchAll(/([A-Z]{3})\s*-\s*([A-Z]{3})/g)].map((x) => [x[1], x[2]]);
      const times = [...(m[6] || "").matchAll(/(\d{2})(\d{2})\s*-\s*\d{4}/g)].map((x) => `${x[1]}:${x[2]}`);
      const dt = findDate(m[4], refMs);
      if (!dt || !legs.length || legs.some(([a, b]) => !isAirport(a) || !isAirport(b))) continue;
      legs.forEach(([from, to], i) => out.push({ airlineCode: m[1], flight: `${m[1]} ${nums[i] || nums[nums.length - 1]}`, from, to, date: dt.iso, depTime: times[i] || "" }));
    }
    return out;
  }

  function dedupeSegments(segs) {
    const seen = new Set();
    return segs.filter((s) => { const k = `${s.flight}|${s.date}|${s.from}`; if (seen.has(k)) return false; seen.add(k); return true; });
  }

  function extractSegments(text, refMs) {
    const t = normalize(text);
    const r = segmentsRevised(t, refMs);
    if (r.length) return dedupeSegments(r);
    const a = segmentsCityStyle(t);
    if (a.length) return dedupeSegments(a);
    return dedupeSegments(segmentsIataStyle(t, refMs));
  }

  // ---------- ids & money ----------
  const PNR_STOP = new Set(["TICKET", "NUMBER", "STATUS", "SECTOR", "FLIGHT", "BOOKED", "REFUND", "CANCEL", "TRAVEL", "ADULTS", "DETAIL", "PERSON", "AMOUNT", "ONWARD", "RETURN", "DEPART", "ARRIVE", "AIRWAY", "PLEASE", "BOOKING", "CHANGE", "SELECT"]);
  function extractPNR(text) {
    const t = normalize(text);
    const re = /\bPNR\b/gi;
    let m;
    while ((m = re.exec(t))) {
      const slice = t.slice(m.index + 3, m.index + 130);
      const tok = /\b(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}\b/g;
      let k;
      while ((k = tok.exec(slice))) if (!PNR_STOP.has(k[0])) return k[0];
    }
    return null;
  }

  function extractPNRs(text) {
    const t = normalize(text);
    const out = [];
    const re = /\bPNR\b/gi;
    let m;
    while ((m = re.exec(t))) {
      const slice = t.slice(m.index + 3, m.index + 130);
      const tok = /\b(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}\b/g;
      let k;
      while ((k = tok.exec(slice))) if (!PNR_STOP.has(k[0])) { if (!out.includes(k[0])) out.push(k[0]); break; }
    }
    return out;
  }

  function extractBookingIds(text) {
    const t = normalize(text);
    const ids = new Set();
    const re = /(?:booking\s*(?:id|ref(?:erence)?)(?:\s*(?:no\.?|number))?|order\s*(?:reference|ref|id)(?:[\s-]*number)?|trip\s*id|ref\s*id|itinerary\s*(?:no|number))\s*[:.\-#]?\s*([A-Za-z0-9]{8,})/gi;
    let m;
    while ((m = re.exec(t))) if (/^[A-Z0-9]+$/.test(m[1]) && /\d/.test(m[1])) ids.add(m[1]);
    for (const r of [/\bIF\d{10,}\b/g, /\bNF[A-Z0-9]{10,}\b/g]) { let k; while ((k = r.exec(t))) ids.add(k[0]); }
    return [...ids];
  }

  const money = (s) => { const v = parseFloat(String(s).replace(/,/g, "")); return isFinite(v) && v >= 300 && v <= 2000000 ? Math.round(v) : null; };
  const CUR = "(?:INR|Rs\\.?|₹)";
  function extractAmount(text) {
    const t = normalize(text);
    const pats = [
      new RegExp(`(?:You\\s*paid|Amount\\s*Paid|Total\\s*Paid|Total\\s*Amount\\s*Paid)\\b[^₹\\d]{0,60}?${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`(?:Total\\s*Fare|Total\\s*Price|Total\\s*Amount|Grand\\s*Total|Net\\s*Amount|Total\\s*Payable)\\s*[:\\-]?\\s*(?:\\(\\s*${CUR}\\s*\\))?\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`payment\\s*of\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`\\bTotal\\s*[:\\-]?\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`Selected\\s*Fare\\b[^₹\\d]{0,60}?${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`Total\\s*Flight\\s*Price\\s*[:\\-]?\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`(?:Invoice\\s*(?:Total|Value|Amount))\\s*[:\\-]?\\s*${CUR}?\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
    ];
    for (const p of pats) { const m = p.exec(t); if (m) { const v = money(m[1]); if (v) return v; } }
    return null;
  }

  function extractRefund(subject, text) {
    const t = normalize(`${subject} . ${text}`);
    const pats = [
      new RegExp(`refund(?:ed)?(?:\\s*amount)?(?:\\s*of)?\\s*[:\\-]?\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i"),
      new RegExp(`${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)\\s*(?:has been|will be|is)?\\s*(?:successfully\\s*)?refund`, "i"),
    ];
    for (const p of pats) { const m = p.exec(t); if (m) { const v = parseFloat(m[1].replace(/,/g, "")); if (v > 0) return Math.round(v); } }
    return 0;
  }

  // ---------- traveller & journeys ----------
  // Returns true/false if the email names the traveller, null if no name check is configured.
  function mentionsTraveller(text, name, firstOnly) {
    const toks = (name || "").trim().split(/\s+/).filter(Boolean).map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!toks.length) return null;
    const t = (text || "").replace(/[\w.+-]+@[\w.-]+\.\w+/g, " "); // ignore email addresses like spandanpan@gmail.com
    const sep = "[\\s.,_/-]*";
    const pats = firstOnly ? [toks[0]] : [toks.join(sep), [...toks].reverse().join(sep)];
    return pats.some((p) => new RegExp(`(^|[^a-z])${p}([^a-z]|$)`, "i").test(t));
  }

  // Groups a booking's segments into journeys: consecutive legs that connect (B->C right after A->B
  // within ~1 day) form one connecting journey.
  function splitJourneys(segs) {
    const s = [...segs].sort((a, b) => (a.date + a.depTime).localeCompare(b.date + b.depTime));
    const out = [];
    for (const seg of s) {
      const cur = out[out.length - 1];
      const last = cur && cur.segments[cur.segments.length - 1];
      const gapDays = last ? (Date.parse(seg.date) - Date.parse(last.date)) / 864e5 : 99;
      if (cur && last.to === seg.from && gapDays <= 1 && seg.to !== cur.segments[0].from) cur.segments.push(seg);
      else out.push({ segments: [seg] });
    }
    return out.map((j) => ({
      segments: j.segments,
      from: j.segments[0].from,
      to: j.segments[j.segments.length - 1].to,
      via: j.segments.slice(0, -1).map((x) => x.to),
      direct: j.segments.length === 1,
    }));
  }

  // ---------- aggregation ----------
  // msgs: [{id, subject, from, date(ms), text}]  ->  bookings[]
  function buildBookings(msgs, opts = {}) {
    const sorted = [...msgs].sort((a, b) => a.date - b.date);
    const bookings = [];
    const byKey = new Map();
    const RANK = { ota: 3, airline: 2, unknown: 1 };

    const register = (b) => { for (const k of keysOf(b)) byKey.set(k, b); };
    const keysOf = (b) => [...new Set([b.pnr, ...(b.pnrs || []), ...b.bookingIds])].filter(Boolean);
    const find = (pnr, ids, pnrs = []) => (pnr && byKey.get(pnr)) || pnrs.map((k) => byKey.get(k)).find(Boolean) || ids.map((i) => byKey.get(i)).find(Boolean) || null;

    const parsedCache = new Map();
    const parse = (m) => {
      if (!parsedCache.has(m.id)) {
        const plat = detectPlatform(m.from, m.text);
        parsedCache.set(m.id, {
          kind: classify(m.subject),
          plat,
          pnr: extractPNR(`${m.subject} . ${m.text}`) || m.llm?.pnr || null,
          pnrs: [...new Set([...extractPNRs(`${m.subject} . ${m.text}`), m.llm?.pnr].filter(Boolean))],
          ids: extractBookingIds(`${m.subject} . ${m.text}`),
          amount: extractAmount(m.text) || m.llm?.amount || null,
          segs: m.llm?.segments?.length ? m.llm.segments : null,
        });
      }
      return parsedCache.get(m.id);
    };

    // Pass 1: booking confirmations / itineraries
    for (const m of sorted) {
      const p = parse(m);
      if (p.kind !== "booking") continue;
      const segs = p.segs || extractSegments(m.text, m.date);
      if (!segs.length) { m._unparsed = true; continue; }
      let b = find(p.pnr, p.ids, p.pnrs);
      const named = mentionsTraveller(m.text, opts.traveller, false);
      if (!b) {
        b = newBooking(m, p, segs);
        b.traveller = named; // null = no filter configured
        bookings.push(b);
      } else {
        if (named) b.traveller = true;
        // later email for same booking (e.g. revised itinerary or airline copy of an OTA booking)
        if (m.date >= b._segDate) {
          if (/revis|reschedul|schedule change|change in|updated itinerary/i.test(m.subject)) {
            // a schedule change replaces only the journey it is about (e.g. SXR->BLR now via DEL)
            if (replaceJourney(b, segs)) b._segDate = m.date;
          } else if (segs.length >= b.segments.length) { b.segments = segs; b._segDate = m.date; }
        }
        if (RANK[p.plat.type] > RANK[b.platformType]) { b.platform = p.plat.name; b.platformType = p.plat.type; }
        b.messageIds.push(m.id);
        if (!b.pnr && p.pnr) b.pnr = p.pnr;
        for (const k of p.pnrs) if (!b.pnrs.includes(k)) b.pnrs.push(k);
        for (const i of p.ids) if (!b.bookingIds.includes(i)) b.bookingIds.push(i);
      }
      if (p.amount) setPrice(b, p.amount, RANK[p.plat.type] + 0.5);
      register(b);
    }

    // Pass 2: evidence emails (check-in, seats, boarding) can reveal bookings with no confirmation mail
    for (const m of sorted) {
      const p = parse(m);
      if (p.kind !== "evidence") continue;
      const segs = segmentsNotification(m.subject, normalize(m.text), m.date);
      let b = find(p.pnr, p.ids, p.pnrs) || linkByText(m, bookings) || (segs[0] && byFlight(segs[0]));
      if (b) { b.messageIds.push(m.id); if (segs[0]) splitAtStop(b, segs[0]); continue; }
      if (!segs.length || !p.pnr) continue;
      b = newBooking(m, p, segs);
      b.traveller = mentionsTraveller(`${m.subject} ${m.text}`, opts.traveller, true);
      b.platform = `${AIRLINES[segs[0].airlineCode] || p.plat.name} website?`;
      b.platformType = "unknown";
      b.inferred = true;
      bookings.push(b);
      register(b);
    }

    // Pass 3: invoices, refunds, cancellations
    for (const m of sorted) {
      const p = parse(m);
      if (!["invoice", "refund", "cancel"].includes(p.kind)) continue;
      const b = find(p.pnr, p.ids, p.pnrs) || linkByText(m, bookings);
      if (!b) continue;
      b.messageIds.push(m.id);
      if (p.kind === "invoice" && p.amount) setPrice(b, p.amount, RANK[p.plat.type]);
      if (p.kind === "refund" || p.kind === "cancel") {
        let r = extractRefund(m.subject, m.text);
        if (!r && p.kind === "cancel" && b.price) {
          const ch = new RegExp(`Total\\s*(?:Cancellation\\s*)?Charges?\\s*[:\\-]?\\s*${CUR}\\s*([\\d,]+(?:\\.\\d{1,2})?)`, "i").exec(normalize(m.text));
          if (ch) r = Math.max(0, b.price - Math.round(parseFloat(ch[1].replace(/,/g, ""))));
        }
        if (r && !b._refundMsgs.has(r)) { b.refund += r; b._refundMsgs.add(r); }
        if (p.kind === "cancel") b.status = "cancelled";
      }
    }

    // Final de-dup: merge bookings that share any PNR / booking ID, then drop any flight
    // (same flight number + date) that still appears in more than one booking.
    for (let i = 0; i < bookings.length; i++) {
      for (let j = i + 1; j < bookings.length; j++) {
        const a = bookings[i], c = bookings[j];
        const ka = new Set(keysOf(a));
        if (!keysOf(c).some((k) => ka.has(k))) continue;
        const [keep, drop] = RANK[a.platformType] >= RANK[c.platformType] ? [a, c] : [c, a];
        for (const s of drop.segments) if (!keep.segments.some((x) => x.flight === s.flight && x.date === s.date && x.from === s.from)) keep.segments.push(s);
        for (const k of keysOf(drop)) if (k !== keep.pnr && !keep.pnrs.includes(k) && !keep.bookingIds.includes(k)) keep.pnrs.push(k);
        keep.messageIds.push(...drop.messageIds);
        if (drop._priceRank > keep._priceRank) { keep.price = drop.price; keep._priceRank = drop._priceRank; }
        keep.refund = Math.max(keep.refund, drop.refund);
        if (drop.status === "cancelled") keep.status = "cancelled";
        if (keep.traveller !== true && drop.traveller != null) keep.traveller = keep.traveller || drop.traveller;
        bookings.splice(bookings.indexOf(drop), 1);
        i = -1; break;
      }
    }
    const seenFlight = new Map();
    for (const b of [...bookings].sort((x, y) => RANK[y.platformType] - RANK[x.platformType])) {
      b.segments = b.segments.filter((s) => {
        const k = `${s.flight}|${s.date}|${s.from}`;
        if (seenFlight.has(k) && seenFlight.get(k) !== b) return false;
        seenFlight.set(k, b);
        return true;
      });
    }
    for (let i = bookings.length - 1; i >= 0; i--) if (!bookings[i].segments.length) bookings.splice(i, 1);

    for (const b of bookings) {
      delete b._segDate; delete b._priceRank; delete b._refundMsgs;
      b.segments.sort((x, y) => (x.date + x.depTime).localeCompare(y.date + y.depTime));
      b.date = b.segments[0].date;
      b.airline = AIRLINES[b.segments[0].airlineCode] || b.segments[0].airlineCode;
      b.netSpend = b.price != null ? Math.max(0, b.price - b.refund) : null;
      b.journeys = splitJourneys(b.segments);
    }
    bookings.sort((a, b) => b.date.localeCompare(a.date));
    const others = bookings.filter((b) => b.traveller === false);
    const mine = bookings.filter((b) => b.traveller !== false);
    const unparsed = sorted.filter((m) => m._unparsed && /flight|PNR|airline/i.test(m.text)).map((m) => ({ id: m.id, subject: m.subject, from: m.from, date: m.date }));
    return { bookings: mine, others, unparsed };

    function newBooking(m, p, segs) {
      return {
        key: p.pnr || p.ids[0] || m.id,
        pnr: p.pnr, pnrs: [...p.pnrs], bookingIds: [...p.ids],
        platform: p.plat.name, platformType: p.plat.type,
        segments: segs, price: null, refund: 0, status: "confirmed",
        bookedOn: m.date, primaryMessageId: m.id, messageIds: [m.id],
        _segDate: m.date, _priceRank: 0, _refundMsgs: new Set(),
      };
    }
    function byFlight(ev) {
      return bookings.find((b) => b.segments.some((x) => x.flight === ev.flight && x.date === ev.date)) || null;
    }
    // A notice like "6E 2356 from IXJ to DEL" for a booked "6E 2356 SXR-DEL" means the flight stops
    // at IXJ on the way: split it into SXR-IXJ + IXJ-DEL (same flight number).
    function splitAtStop(b, ev) {
      const i = b.segments.findIndex((x) => x.flight === ev.flight && x.date === ev.date);
      if (i < 0) return;
      const s = b.segments[i];
      if (s.from === ev.from && s.to === ev.to) return;
      let parts = null;
      if (s.to === ev.to && s.from !== ev.from) parts = [{ ...s, to: ev.from, stop: true }, { ...s, from: ev.from, depTime: ev.depTime || "", stop: true }];
      else if (s.from === ev.from && s.to !== ev.to) parts = [{ ...s, to: ev.to, stop: true }, { ...s, from: ev.to, depTime: "", stop: true }];
      if (parts) b.segments.splice(i, 1, ...parts);
    }
    function replaceJourney(b, segs) {
      const nj = { from: segs[0].from, to: segs[segs.length - 1].to, date: segs[0].date };
      const old = splitJourneys(b.segments);
      const near = (d) => Math.abs(Date.parse(d) - Date.parse(nj.date)) <= 3 * 864e5;
      let idx = old.findIndex((j) => j.from === nj.from && j.to === nj.to);
      if (idx < 0) idx = old.findIndex((j) => j.from === nj.from && near(j.segments[0].date));
      if (idx < 0) idx = old.findIndex((j) => j.to === nj.to && near(j.segments[0].date));
      if (idx < 0) { if (segs.length >= b.segments.length) { b.segments = segs; return true; } return false; }
      old[idx] = { segments: segs };
      b.segments = old.flatMap((j) => j.segments);
      return true;
    }
    function setPrice(b, amt, rank) { if (rank > b._priceRank) { b.price = amt; b._priceRank = rank; } }
    function linkByText(m, list) {
      const subj = (m.subject || "").toUpperCase();
      const body = normalize(m.text);
      for (const b of list) {
        for (const k of keysOf(b)) {
          if (subj.includes(k) || new RegExp(`\\b${k}\\b`).test(body)) return b;
        }
      }
      return null;
    }
  }

  // Gmail search query covering confirmations, invoices, refunds and airline notifications
  function gmailQuery(months) {
    const senders = ["ixigo.com", "makemytrip.com", "goibibo.com", "zen2goibibo.com", "cleartrip.com", "easemytrip.com", "yatra.com", "paytm.com", "smartbuyoffers.co", "goindigo.in", "airindia.com", "airindiaexpress.com", "transaction.airindiaexpress.com", "aixflightinformation.airindiaexpress.com", "akasaair.com", "travel-akasaair.in", "akasaair.in", "spicejet.com", "airvistara.com", "emirates.com", "qatarairways.com", "singaporeair.com", "airasia.com", "booking.com", "expedia.co.in", "amazon.in"];
    const from = senders.map((s) => `from:${s}`).join(" OR ");
    return `newer_than:${months}m (${from}) (flight OR PNR OR itinerary OR e-ticket OR boarding) -subject:(hotel OR homestay OR cab OR bus OR train OR holiday)`;
  }

  const api = { segmentsRevised, extractPNRs, mentionsTraveller, splitJourneys, normalize, classify, detectPlatform, extractSegments, segmentsNotification, extractPNR, extractBookingIds, extractAmount, extractRefund, buildBookings, gmailQuery, findDate, cityToIata };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_PARSER = api;
})(typeof self !== "undefined" ? self : this);
