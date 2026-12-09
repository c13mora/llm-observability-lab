# LLM tracing conventions (Langfuse)

**Audience:** engineers adding or changing an LLM feature, and analysts who
model the resulting data. **Applies to:** Langfuse Python SDK v5
(`langfuse==5.3.0`). Reference implementation: `src/scam_detector.py`.

The goal: every LLM call can be **found, costed, attributed to a tenant and
graded**, and no personal data leaves the application.

## 1. Trace structure

- **One trace = one unit of work a user or system asked for.** Here: one
  transaction screened.
- The root span wraps the whole request. Each meaningful step is a child.
- **Exactly one generation per LLM call.** If a library also auto-instruments
  the call (the Anthropic SDK does), filter one of them out with
  `should_export_span`. Two generations per call double tokens and cost in
  every downstream sum.

```
scam_detector.txn_screening            <- trace name
└── scam_detector.txn_screening.check     span (root)
    ├── scam_detector.txn_screening.redact    span
    └── scam_detector.txn_screening.classify  generation
score: correct (BOOLEAN), attached to the trace
```

## 2. Naming

| Thing | Pattern | Example |
|---|---|---|
| Trace name | `service.feature` | `scam_detector.txn_screening` |
| Observation name | `service.feature.step` | `scam_detector.txn_screening.classify` |
| Score name | `snake_case` metric | `correct` |
| Tags | `feature`, `key:value` | `txn_screening`, `prompt:v2` |

Lowercase, dots between levels, underscores within a level. Names are
`group by` keys downstream: never put IDs or free text in a name.

## 3. Required attributes on every trace

Set once per request with `propagate_attributes(...)`, so every observation
inherits them. Process-level values are set on the `Langfuse(...)` client.

| Attribute | Where it is set | Value | Why |
|---|---|---|---|
| `user_id` | `propagate_attributes` | salted SHA-256 of the email, `u_<16 hex>` | per-user views without PII |
| `session_id` | `propagate_attributes` | groups related traces (here: one batch run) | session totals |
| `metadata.tenant_id` | `propagate_attributes` | bank / credit union slug | cost and quality per customer |
| `version` | `propagate_attributes` | prompt version, e.g. `v2` | compare prompt versions |
| `tags` | `propagate_attributes` | feature + `prompt:<version>` | fast UI filters |
| `environment` | `Langfuse(environment=...)` | `dev` / `staging` / `prod` | never mix test and prod data |
| `release` | `Langfuse(release=...)` | app version, e.g. `0.2.0` | separate data from fixed/buggy code |

Metadata values passed to `propagate_attributes` must be strings of 200
characters or fewer (the SDK drops anything else with a warning).

## 4. Required fields on every generation

Set with `langfuse.update_current_generation(...)`:

- `model`: the model that **actually answered** (`response.model`), not the
  one requested. With fallbacks they can differ.
- `model_parameters`: e.g. `effort`, `max_tokens`.
- `usage_details`: `{"input": ..., "output": ...}`. Langfuse computes cost from
  these plus the model price. If cost shows as 0, the model is missing from
  Langfuse's price list: add it under Project Settings → Models.
- `output`: the model's **raw text**, not only the parsed result. Without it a
  misclassification can't be debugged.
- `metadata.prompt_version`.

## 5. Scores

- Name, data type and meaning are fixed per score (`correct`: BOOLEAN, 1 if
  prediction = ground-truth label).
- Ground truth usually arrives **after** the trace (an analyst or customer
  confirms the scam later). Keep the trace id and attach the score with
  `langfuse.create_score(trace_id=...)`. Downstream models must expect scores
  to arrive late.
- Put the reason in `comment` (e.g. `predicted=scam label=normal`).

## 6. PII: redact before data leaves the app

Data leaves the app at two boundaries: the **LLM provider** and the
**observability vendor**. Both receive only redacted data.

1. **Redact first:** emails, phone numbers and account numbers become
   `<EMAIL>`, `<PHONE>`, `<ACCOUNT_NO>` before the prompt is built.
2. **Don't let the decorator capture raw records:** `@observe` records
   function arguments as input by default. Any function that receives a raw
   record uses `capture_input=False` and records the redacted text instead.
3. **Pseudonymise identifiers:** `user_id` is a salted hash. The salt lives in
   `.env` and is never committed. An unsalted hash of an email can be reversed
   by hashing a list of known emails.
4. **Safety net:** `Langfuse(mask=...)` re-applies redaction to every
   input, output and metadata value right before export. It is the last line
   of defence, not the main control.
5. **Verify:** after changing instrumentation, search exported data for raw
   PII (e.g. `@` in inputs, phone patterns).

## 7. Sampling

- `sample_rate` (or `LANGFUSE_SAMPLE_RATE`), 0 to 1, default 1. The decision
  is **per trace**: a trace is kept or dropped with all its observations
  **and scores**.
- `dev` / `staging`: 1.0. `prod`: start at 1.0, lower only when volume or
  vendor cost requires it.
- If sampling is below 1.0, Langfuse totals (cost, error counts) are
  **samples, not totals**. Scale them, or reconcile cost against the LLM
  provider's billing data. Record the rate in use next to any dashboard.

## 8. Checklist for a new LLM feature

- [ ] Trace and observation names follow `service.feature.step`
- [ ] One generation per LLM call (check for auto-instrumentation duplicates)
- [ ] All required trace attributes set (section 3)
- [ ] Generation has model, parameters, usage and raw output (section 4)
- [ ] No raw PII in exported inputs, outputs or metadata (section 6)
- [ ] At least one score defined, with how its ground truth is obtained
- [ ] Release bumped when instrumentation changes
