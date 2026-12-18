// Shapes data for the Python server and back. No model calls here.
//   compactBookings()   the bookings on screen -> the compact JSON the server puts in the prompt
//   bookingToParserLLM() a Pydantic-validated Booking from /ai/extract -> the parser's LLM-fallback format
(function (root) {
  function compactBookings(list, haversineKm) {
    return list.map((b) => ({
      date: b.date, status: b.status, platform: b.platform, airline: b.airline, pnr: b.pnr || null,
      net_paid_inr: b.netSpend ?? null, refund_inr: b.refund || 0,
      segments: b.segments.map((s) => ({ flight: s.flight, from: s.from, to: s.to, date: s.date, km: haversineKm ? haversineKm(s.from, s.to) : undefined })),
    }));
  }

  // ---- "Flying year in review" (streamed story) ----
  const WRAPPED_SCHEMA = {
    type: "object",
    additionalProperties: false,
    required: ["title", "persona", "story", "chapters", "superlatives", "closing_line"],
    properties: {
      title: { type: "string", minLength: 3, maxLength: 80, description: "Catchy title for the year, e.g. \"18 Months, 11 Take-offs\"" },
      persona: { type: "string", minLength: 3, maxLength: 60, description: "A fun traveller persona, e.g. \"The Bengaluru–Kolkata Commuter\"" },
      story: { type: "string", minLength: 200, maxLength: 1800, description: "120-250 words, 2-3 short paragraphs separated by a blank line, second person, warm and witty, using real numbers from the stats" },
      chapters: {
        type: "array", minItems: 2, maxItems: 6,
        items: { type: "object", additionalProperties: false, required: ["when", "headline"], properties: { when: { type: "string", description: "Month and year, e.g. Jun 2026" }, headline: { type: "string", maxLength: 90 } } },
      },
      superlatives: {
        type: "array", minItems: 3, maxItems: 5,
        items: { type: "object", additionalProperties: false, required: ["label", "value"], properties: { label: { type: "string", maxLength: 40 }, value: { type: "string", maxLength: 40 } } },
      },
      closing_line: { type: "string", maxLength: 160, description: "One upbeat sign-off sentence looking ahead" },
    },
  };

  const WRAPPED_SYSTEM = [
    "You write a short, personal \"year in review\" of someone's flights, in the spirit of Spotify Wrapped.",
    "Use ONLY the stats and bookings given. Every number you mention must come from them (you may round km and ₹).",
    "Second person (\"you\"), warm, a little witty, no clichés about wanderlust. Indian context: ₹ with Indian digit grouping.",
    "Cancelled bookings were not flown; mention them only as a light aside if they exist.",
    "chapters = 2-6 moments in date order (a busy month, a new city, a long trip, a connection through somewhere unusual).",
    "superlatives = 3-5 short label/value pairs (e.g. Most flown route / BLR → CCU).",
  ].join("\n");

  function bookingToParserLLM(d) {
    if (!d || !d.is_flight_booking) return { segments: [] };
    return {
      pnr: d.pnrs?.[0] || null,
      amount: d.total_paid_inr ?? null,
      segments: (d.segments || []).map((s) => ({ airlineCode: s.flight.slice(0, 2), flight: s.flight, from: s.from, to: s.to, date: s.date, depTime: s.departure_time || "" })),
    };
  }


  const api = { compactBookings, bookingToParserLLM };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FT_SHAPE = api;
})(typeof self !== "undefined" ? self : this);
