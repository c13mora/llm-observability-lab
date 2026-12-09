# 001 — Instrument the scam detector with Langfuse: one generation per call, late scores, redact first

- **Status:** Accepted
- **Date:** 2026-12-08
- **Code:** [`src/scam_detector.py`](../../src/scam_detector.py),
  [`docs/tracing_conventions.md`](../tracing_conventions.md)

## Context

Goal: hands-on experience with LLM observability in Langfuse (Python SDK v5,
`langfuse==5.3.0`), on a small scam classifier for transactions of older
adults. Data: 12 made-up transactions (6 scam, 6 normal) across 3 fake banks
(the tenants) in `data/transactions.csv`. Model: `claude-opus-5` at `low`
effort through `anthropic==2.18.0`. Two prompt versions: v1 (one line) and v2
(scam and normal signals listed).

## 1. Exactly one generation per LLM call

The first run (release `0.1.0`) stored **4 observations per trace instead of
3**. The Anthropic SDK emits its own OpenTelemetry span
(`anthropic.messages.create`, scope `com.anthropic.sdk.python`) and Langfuse
v5 exports such spans by default. Each call was stored twice, with the same
cost on each copy, so summing generation cost gave **$0.0700 for a run that
cost $0.0350**.

Decision: keep our own `classify` generation and drop the SDK's span with
`should_export_span`. Release bumped to `0.2.0` to mark the fix.

| Alternative | Why not |
|---|---|
| Keep the SDK span, make `classify` a plain span | Loses our naming convention, the redacted input and the raw output (the SDK span had neither input nor output) |
| Keep both, deduplicate in dbt | Every consumer would have to know about the trap; a raw sum in the UI stays wrong |

## 2. Scores attached after the trace, by trace id

The `correct` score (BOOLEAN) is created with `create_score(trace_id=...)`
after the trace ends, not inside it. In production the ground truth (a
confirmed scam) arrives days later, so this matches the real flow, and
downstream models must expect late-arriving scores.

| Alternative | Why not |
|---|---|
| `score_current_trace()` inside the request | Only works when the label is known at request time, which it isn't in production |

## 3. Redact before data leaves the app

Descriptions go to two outside parties: the LLM provider and Langfuse.
Emails, phone numbers and account numbers are replaced before the prompt is
built. Functions that receive the raw record use `capture_input=False`,
because `@observe` records function arguments by default. This was a gap in
the first draft, caught before any run. `user_id` is a salted SHA-256 hash.
`Langfuse(mask=...)` re-applies redaction at export as a safety net only.

| Alternative | Why not |
|---|---|
| Rely on `mask=` alone | It protects Langfuse but not the LLM provider, and a single regex net is not a primary control |
| Unsalted hash of the email | Reversible by hashing a list of known emails |

## 4. Record the raw model output; parse strictly

v1 answers were often paragraphs (up to 328 output tokens), not one word.
The first parser searched the whole text for "scam", so "Normal, not a scam"
would count as scam. Because only the parsed label was stored, the one v1
miss (T004) could not be explained. Now the generation's output is the raw
text, and the parser reads only the first word. Anything else is
`unparseable`, not a guess.

## 5. Model: Claude Opus 5 at low effort

Chosen by Carlos over Claude Haiku 4.5 ($1/$5 per million tokens vs $5/$25).
`fallbacks="default"` re-runs a safety-declined request on Anthropic's
recommended fallback model; the generation records `response.model`, the
model that actually answered.

## Consequences

- Cost analysis must exclude release `0.1.0` (cost doubled), or keep only
  generations named `*.classify`.
- 12 items cannot show an accuracy difference between prompts: v1 scored
  11/12 on its first run and 12/12 on its second. Prompt comparisons here are
  about cost and latency.
- Regex redaction only catches known formats. Names or addresses in free
  text would pass through.

## Verification

Release `0.2.0` runs, all figures pulled back from the Langfuse API:

| | v1 | v2 |
|---|---|---|
| Observations per trace | 3 (36 per run) | 3 (36 per run) |
| `correct` scores | 12, sum 12 | 12, sum 12 |
| Total cost, 12 calls | $0.0405 | $0.0211 |
| Average input / output tokens | 98 / 115 | 332 / 4 |
| Median / max latency | 2.08 s / 5.57 s | 0.76 s / 1.03 s |

- v2 is 48% cheaper despite 3.4× more input tokens: output tokens cost 5×
  input, and v2 answers in one word.
- PII scan of exported inputs, outputs and metadata (both `0.2.0` runs):
  0 emails, 0 raw phone numbers, 6 `<PHONE>` placeholders per run, user ids
  hashed (`u_...`).
- Release `0.1.0` serves as the "before" state for decision 1: 48
  observations for 12 traces; summed manual and SDK generation cost were both
  $0.034975.
- Parser tested on 7 sample answers (including "Normal - this is not a
  scam." → `normal`, "This looks like a scam." → `unparseable`, and a refusal).
- Not checked: no automated tests or linting exist yet; the PII patterns
  were tested on sample strings, not on a broader corpus.
