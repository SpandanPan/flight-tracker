# Wingspan LLM benchmark

Run: 2026-12-18T18:41:05+0530 · 14 tasks per model · structured mode: native · validator: pydantic 2.12.5 · temperature 0

## Short table

| Model | Tasks | Success | Valid JSON (1st try → after retry) | Avg latency | Cost |
|---|---|---|---|---|---|
| gemini-3.5-flash | 14 | 2/14 (14%) | 14% → 14% | 4.60 s (first token 31.85 s) | $0.00465 ($0.00033 each) |
| gemini-3.1-flash-lite | 14 | 13/14 (93%) | 93% → 100% | 1.77 s (first token 1.16 s) | $0.00855 ($0.00061 each) |

## Full table

| Model | Success | Valid JSON (1st try) | Schema-valid (1st try) | Schema-valid (after 1 retry) | Retries used | Extraction | Q&A | Avg first token | Avg latency | p95 latency | Tokens in / out | Total cost | Cost / task |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gemini-3.5-flash | 2/14 (14%) | 14% | 14% | 14% | 0 | 2/9 | 0/5 | 31.85 s | 4.60 s | 33.71 s | 1,742 / 226 | $0.00465 | $0.00033 |
| gemini-3.1-flash-lite | 13/14 (93%) | 100% | 93% | 100% | 1 | 9/9 | 4/5 | 1.16 s | 1.77 s | 3.32 s | 16,793 / 2,898 | $0.00855 | $0.00061 |

Success = Pydantic-valid output **and** correct content (extraction: same PNRs, flights, route, date and paid amount as the gold answer; questions: the headline value matches). Latency includes the retry when one was needed. Pydantic also enforces semantic rules (real dates, origin ≠ destination, a non-flight email has no flights or price, INR/km answers are numbers).
Cost uses list prices per 1M tokens (USD), checked 2026-12-18: gemini-3.5-flash $1.5 in / $9.0 out; gemini-3.1-flash-lite $0.25 in / $1.5 out.

## Per task

| Task | gemini-3.5-flash | gemini-3.1-flash-lite |
|---|---|---|
| x1-ixigo-oneway | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.78 s |
| x2-indigo-connecting | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.62 s |
| x3-mmt-other-passenger | ✅ 30.71 s | ✅ 1.49 s |
| x4-smartbuy-fare-breakup | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.36 s |
| x5-yatra-paid-vs-list | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.30 s |
| x6-aix-direct | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.69 s |
| x7-indigo-schedule-change | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.73 s |
| x8-hotel-negative | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.11 s |
| x9-roundtrip-two-pnrs | ✅ 33.71 s | ✅ 1.81 s |
| q1-total-spend | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ⚠️ wrong 1.60 s – value 63459.0 ≠ 68462 |
| q2-indigo-flights | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 2.40 s |
| q3-top-route | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.73 s |
| q4-yatra-spend | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ (retried) 3.32 s |
| q5-airline-km | ❌ invalid 0 ms – Gemini 429: You exceeded your current quota, please check your plan and billing details. For more information on this er | ✅ 1.81 s |
