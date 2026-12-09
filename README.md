# LLM observability lab: a tiny scam detector traced with Langfuse

A learning lab: a small LLM classifier that flags likely scams in bank
transactions of older adults, instrumented end to end with
[Langfuse](https://langfuse.com) (Python SDK v5) to see traces, token cost,
latency and quality scores, and to compare two prompt versions.

**Status:** Langfuse instrumentation done. Planned next: pull traces into
DuckDB and model them with dbt (`fct_llm_generations`, cost and accuracy by
prompt version).

## What it shows

- One trace per transaction: `check` → `redact` → `classify` (the LLM call,
  recorded as a generation with model, tokens, cost and latency).
- A `correct` score (1/0) attached to each trace after the fact, the way
  ground truth arrives in production.
- Tracing conventions: naming, required attributes (hashed user, tenant,
  environment, release, prompt version), PII redaction before data leaves the
  app, sampling. See [`docs/tracing_conventions.md`](docs/tracing_conventions.md).
- Choices, alternatives, and two bugs found along the way (double-counted
  cost, a misleading parser): see
  [`docs/decisions/001-langfuse-instrumentation.md`](docs/decisions/001-langfuse-instrumentation.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/), a free
[Langfuse Cloud](https://us.cloud.langfuse.com) project and an Anthropic API
key. A full run of 12 transactions costs a few cents.

```bash
uv sync
cp .env.example .env        # then fill in your keys
uv run python src/scam_detector.py --prompt-version v1
uv run python src/scam_detector.py --prompt-version v2
```

Then open your Langfuse project → Tracing → Traces and filter by release and
tag `prompt:v1` / `prompt:v2`.

## Data

`data/transactions.csv` holds 12 made-up transactions; any resemblance to
real people or businesses is accidental. Phone numbers use the fictional
555 range and emails the reserved `example.com` domain.
