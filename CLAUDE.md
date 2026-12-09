# CLAUDE.md — Interview prep lab: LLM observability (Langfuse) + Redshift

## Who I am and why this repo exists

I'm Carlos, a Data & Analytics Manager (Buenos Aires) with ~7 years in data: production ETL on AWS (Lambda, RDS), marketing analytics, and a public dbt portfolio project (`olist-analytics`: DuckDB + Snowflake, layered models, incremental, snapshots, 138 tests, GitHub Actions CI).

I'm interviewing for an **Analytics Engineer role at Carefull** (AI-powered fraud protection for older adults; sells to banks and credit unions). Their stack is **AWS + Redshift + dbt**, and the role also **owns an LLM observability platform (Langfuse)**. Those are my two biggest gaps:

- **Gap 1 — LLM observability (Langfuse):** no experience. Goal: real, small, honest hands-on experience + know how I'd model traces in dbt.
- **Gap 2 — Redshift administration:** I know dbt/Snowflake/AWS, not Redshift internals. Goal: explain the concepts confidently and see them in dbt config.

## How I want you to work with me

- **Teach, don't just do.** I'm learning. Explain each step in plain English before running it, and why it matters for the Carefull role. Keep explanations short.
- **I type, you guide** for the core pieces (the `@observe` functions, the dbt config). Write boilerplate yourself.
- **Check the current Langfuse docs before writing Langfuse code.** The Python SDK was rewritten in 2026 (v4, then v5); older tutorials and your training data may use outdated method names. Use the docs at langfuse.com, not memory.
- **Timebox:** Gap 1 ≈ 90 min, Gap 2 ≈ 60 min. If we're running over, cut scope, not quality. Tell me when to stop.
- **Never help me overstate experience.** Talking points must be honest ("I haven't run X in production; here's what I built to learn it").
- Secrets: API keys go in `.env` (git-ignored). Never print them or commit them.
- Use English for code, comments and README.

## Gap 1 — Langfuse hands-on (≈ 90 min)

### Concepts to explain to me first (5 min, plain English)
Trace (one request end to end) · observation types: span (any step), generation (an LLM call with model, input, output, tokens, cost, latency), event · session / user / tenant · scores (numeric, boolean, categorical; from humans, LLM-as-judge, or code checks) · datasets + experiments · prompt versions · the fact that the SDK is built on OpenTelemetry.

### Build: a tiny "scam detector"
1. **Setup:** Python venv, `pip install langfuse` + one LLM SDK (Anthropic or OpenAI, whichever I have a key for), `.env` with Langfuse keys (US cloud region) and the LLM key. `.gitignore` for `.env`.
2. **Data:** `data/transactions.csv` with ~10 made-up transactions and a true label (`scam` / `normal`), e.g. "Gift card purchase $500, 3rd today" → scam. Make them realistic for older adults (gift cards, wire to new payee, "grandchild in trouble", normal pharmacy/groceries).
3. **Instrument** with `@observe`:
   - `classify(txn)` → calls the LLM (the generation should show model, tokens, cost, latency).
   - `run_batch(items)` → loops, compares prediction vs label, attaches a **score** (1/0 "correct") per trace.
4. **Tracing conventions** — add to every trace: hashed `user_id`, `tenant_id` (fake bank name), `environment`, `release`, `prompt_version`, tags per feature. Write them down in `docs/tracing_conventions.md` (naming like `service.feature.step`, required attributes, **PII redaction before data leaves the app**, sampling).
5. **Compare prompt versions:** run with prompt v1, then a better v2; compare accuracy, cost, and latency in the Langfuse UI. Walk me through what to look at in the UI.
6. **Optional, only if time remains:** pull traces/observations/scores via the Langfuse API into DuckDB and add one dbt model `fct_llm_generations` (grain: one LLM call) with cost and latency, plus one mart: cost and accuracy by `prompt_version`. This can seed my portfolio "Project 4".

### Done when
- I've seen my own traces, costs and scores in Langfuse and can describe them without notes.
- `docs/tracing_conventions.md` exists.
- I can say in 30 seconds how I'd model Langfuse data in Redshift + dbt: exports → S3 → Redshift → `stg_langfuse__traces / __observations / __scores` → `fct_llm_generations` → marts for cost per tenant/feature/day, p95 latency, error rate, eval score by prompt version, LLM cost per alert resolved.

## Gap 2 — Redshift (≈ 60 min, study + dbt config, no cluster needed)

Redshift can't run locally, so this is a **tutoring session**. Do NOT create AWS resources unless I explicitly ask (and if I do, warn me about costs first and give me the clean-up steps).

### Cover these, one at a time, each with a 2–3 line explanation + a tiny SQL/dbt example + one quiz question for me
1. Architecture: leader + compute nodes, slices, columnar MPP; provisioned RA3 vs Serverless (RPUs).
2. Distribution styles: AUTO, KEY, ALL, EVEN — when to use each, and **skew**.
3. Sort keys: compound vs interleaved, zone maps, why date is the usual choice.
4. VACUUM and ANALYZE: what they do, auto vs manual (after big deletes/backfills).
5. WLM: queues, auto WLM, query priorities, concurrency scaling, short query acceleration, query monitoring rules.
6. Loading/exporting: COPY from S3, UNLOAD; why not row-by-row INSERT. Spectrum external tables.
7. Health checks: `SVV_TABLE_INFO` (skew, % unsorted, stale stats), `SYS_QUERY_HISTORY` / `STL_QUERY`, `STL_ALERT_EVENT_LOG`.
8. Access control & guardrails for people **and AI agents**: roles/grants, row-level security, dynamic data masking, `statement_timeout`, WLM rules, usage limits. Design with me: a read-only role for an AI agent scoped to curated marts, PII masked, query timeout.

### dbt-redshift exercise
Take one or two models from my `olist-analytics` repo (if I point you to it) and write how their config would look on Redshift: `dist`, `sort`, `sort_type`, incremental strategy (`append` / `delete+insert` / `merge`), and `bind=False` for late-binding views. Explain each choice from the model's join and filter patterns. Put it in `docs/redshift_design_notes.md`.

### Done when
- I answer the quiz questions correctly without looking.
- `docs/redshift_design_notes.md` exists with dist/sort choices and reasoning for 1–2 models.
- I can say this naturally: "My warehouse experience is Snowflake and DuckDB plus AWS at work, not Redshift admin. The dbt patterns carry over. In Redshift I'd focus on dist and sort keys from real join/filter patterns, WLM so ETL, dashboards and agent queries don't fight, and regular SVV_TABLE_INFO checks for skew and stale stats."

## Wrap-up (last 10 min)
Write `docs/interview_cheatsheet.md`: one-paragraph summary per gap, my honest talking lines, and 3 likely interview questions per gap with short answers. Then quiz me with 5 mixed questions.

## Suggested repo layout
```
llm-observability-lab/
├── CLAUDE.md
├── .env            # git-ignored
├── .gitignore
├── data/transactions.csv
├── src/scam_detector.py
├── docs/
│   ├── tracing_conventions.md
│   ├── redshift_design_notes.md
│   └── interview_cheatsheet.md
└── dbt/            # optional, Gap 1 step 6
```
