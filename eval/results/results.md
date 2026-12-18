# Wingspan LLM benchmark

Run: 2026-12-18T18:05:16+0530 · 14 tasks per model · structured mode: prompt · validator: pydantic 2.12.5 · temperature 0

## Short table

| Model | Tasks | Success | Valid JSON (1st try → after retry) | Avg latency | Cost |
|---|---|---|---|---|---|
| gemini-3.5-flash | 14 | 13/14 (93%) | 93% → 93% | 39.88 s (first token 42.50 s) | $0.0352 ($0.00251 each) |

## Full table

| Model | Success | Valid JSON (1st try) | Schema-valid (1st try) | Schema-valid (after 1 retry) | Retries used | Extraction | Q&A | Avg first token | Avg latency | p95 latency | Tokens in / out | Total cost | Cost / task |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gemini-3.5-flash | 13/14 (93%) | 93% | 93% | 93% | 0 | 8/9 | 5/5 | 42.50 s | 39.88 s | 139.99 s | 14,319 / 1,521 | $0.0352 | $0.00251 |

Success = Pydantic-valid output **and** correct content (extraction: same PNRs, flights, route, date and paid amount as the gold answer; questions: the headline value matches). Latency includes the retry when one was needed. Pydantic also enforces semantic rules (real dates, origin ≠ destination, a non-flight email has no flights or price, INR/km answers are numbers).
Cost uses list prices per 1M tokens (USD), checked 2026-12-18: gemini-3.5-flash $1.5 in / $9.0 out.

## Per task

| Task | gemini-3.5-flash |
|---|---|
| x1-ixigo-oneway | ✅ 27.53 s |
| x2-indigo-connecting | ✅ 33.84 s |
| x3-mmt-other-passenger | ✅ 37.30 s |
| x4-smartbuy-fare-breakup | ✅ 139.99 s |
| x5-yatra-paid-vs-list | ✅ 38.96 s |
| x6-aix-direct | ✅ 35.18 s |
| x7-indigo-schedule-change | ❌ invalid 0 ms – The read operation timed out |
| x8-hotel-negative | ✅ 33.74 s |
| x9-roundtrip-two-pnrs | ✅ 35.98 s |
| q1-total-spend | ✅ 34.86 s |
| q2-indigo-flights | ✅ 35.90 s |
| q3-top-route | ✅ 33.85 s |
| q4-yatra-spend | ✅ 37.62 s |
| q5-airline-km | ✅ 33.57 s |
