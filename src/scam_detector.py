"""Tiny scam detector, instrumented with Langfuse (Python SDK v5).

One transaction = one Langfuse trace:

    scam_detector.txn_screening.check   (span, root of the trace)
    ├── scam_detector.txn_screening.redact     (span)
    └── scam_detector.txn_screening.classify   (generation = the LLM call)
    + score "correct" (1/0), attached afterwards by trace id

Run:  uv run python src/scam_detector.py --prompt-version v1
"""

import argparse
import csv
import hashlib
import os
import re
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from langfuse import Langfuse, get_client, observe, propagate_attributes
from langfuse.span_filter import is_default_export_span

load_dotenv()

MODEL = "claude-opus-5"
# Classification is a simple, high-volume task: low effort keeps thinking (and cost) small.
EFFORT = "low"
SERVICE = "scam_detector"
FEATURE = "txn_screening"
ENVIRONMENT = "dev"
# 0.1.0 exported each LLM call twice (see should_export_span); filter on
# release >= 0.2.0 for correct cost totals.
RELEASE = "0.2.0"
DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "transactions.csv"

PROMPTS = {
    "v1": (
        "Classify this bank transaction as scam or normal. "
        "Answer with one word: scam or normal."
    ),
    "v2": (
        "You are a fraud analyst protecting older adults at a bank.\n"
        "Decide whether the transaction below is a scam the customer is being "
        "manipulated into, or a normal transaction.\n\n"
        "Strong scam signals: several gift cards in a short time; first payment "
        "to a new payee combined with urgency or secrecy; someone impersonating "
        "a relative, the government, the bank or tech support; cash into a "
        "crypto ATM; paying a fee to receive a prize; the customer being on the "
        "phone with a stranger while paying.\n"
        "Normal signals: a long-standing payee or usual merchant; an amount "
        "consistent with the purpose; a small one-off gift with a clear reason; "
        "the customer compared quotes or knows the counterparty.\n"
        "A large amount or a gift card alone is NOT enough to call it a scam.\n\n"
        "Answer with exactly one lowercase word: scam or normal."
    ),
}

# --- PII handling -----------------------------------------------------------
# Redaction runs BEFORE anything leaves the app: the description goes to the
# LLM provider (Anthropic) and to the observability vendor (Langfuse).
PII_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<EMAIL>"),
    (re.compile(r"(?:\+?1[-. ]?)?(?:\(\d{3}\) ?|\b\d{3}[-. ])?\b\d{3}[-. ]\d{4}\b"), "<PHONE>"),
    (re.compile(r"\b\d{8,17}\b"), "<ACCOUNT_NO>"),
]


def redact_text(text: str) -> str:
    for pattern, placeholder in PII_PATTERNS:
        text = pattern.sub(placeholder, text)
    return text


def mask(*, data, **kwargs):
    """Langfuse safety net: re-applies redaction to every input/output/metadata
    value right before export, in case a raw value slips through somewhere."""
    if isinstance(data, str):
        return redact_text(data)
    if isinstance(data, dict):
        return {k: mask(data=v) for k, v in data.items()}
    if isinstance(data, list):
        return [mask(data=v) for v in data]
    return data


def hash_user_id(email: str) -> str:
    # Salted so the hash can't be reversed by hashing a list of known emails.
    salt = os.environ["USER_ID_SALT"]
    return "u_" + hashlib.sha256((salt + email.lower()).encode()).hexdigest()[:16]


def tenant_id(bank: str) -> str:
    return bank.lower().replace(" ", "_")


# --- Clients ----------------------------------------------------------------
def should_export_span(span) -> bool:
    # The Anthropic SDK emits its own OpenTelemetry span for every call, which
    # Langfuse would store as a second generation. Our classify generation is
    # the single source of truth; exporting both doubles tokens and cost.
    scope = span.instrumentation_scope.name if span.instrumentation_scope else ""
    return is_default_export_span(span) and scope != "com.anthropic.sdk.python"


# environment / release / mask are process-level settings, so they live on the client.
langfuse = Langfuse(
    environment=ENVIRONMENT,
    release=RELEASE,
    mask=mask,
    should_export_span=should_export_span,
)
claude = anthropic.Anthropic()


def call_claude(system_prompt: str, transaction_text: str):
    # fallbacks="default": if Opus 5's safety classifier declines, the API
    # re-runs the request on Anthropic's recommended fallback model.
    # response.model then names the model that actually answered.
    return claude.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        system=system_prompt,
        messages=[{"role": "user", "content": transaction_text}],
        output_config={"effort": EFFORT},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )


def response_text(response) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def parse_label(response) -> str:
    if response.stop_reason == "refusal":
        return "refused"
    # Only the first word counts. Searching the whole text misreads answers
    # like "Normal - this is not a scam" as scam. If the model doesn't follow
    # the format, report "unparseable" rather than guess.
    words = re.findall(r"[a-z]+", response_text(response).lower())
    if words and words[0] in ("scam", "normal"):
        return words[0]
    return "unparseable"


def load_transactions() -> list[dict]:
    with DATA_FILE.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# --- Instrumented pipeline (you type the TODOs) -------------------------------


# capture_input=False: @observe would otherwise record the raw txn (email,
# phone numbers) as this span's input. Only the redacted output is recorded.
@observe(name=f"{SERVICE}.{FEATURE}.redact", capture_input=False)
def redact(txn: dict) -> str:
    return (
        f"Amount: ${txn['amount_usd']}\n"
        f"Merchant: {txn['merchant']}\n"
        f"Channel: {txn['channel']}\n"
        f"Description: {redact_text(txn['description'])}"
    )


# capture_output=False: the generation's output is the model's raw text (set
# below), not the parsed label, so misclassifications can be debugged.
@observe(name=f"{SERVICE}.{FEATURE}.classify", as_type="generation", capture_output=False)
def classify(transaction_text: str, prompt_version: str) -> str:
    response = call_claude(PROMPTS[prompt_version], transaction_text)
    langfuse.update_current_generation(
        model=response.model,
        model_parameters={"effort": EFFORT, "max_tokens": 2000},
        usage_details={
            "input": response.usage.input_tokens,
            "output": response.usage.output_tokens,
        },
        metadata={"prompt_version": prompt_version},
        output=response_text(response),
    )
    return parse_label(response)


# Root span of the trace. capture_input=False keeps the raw txn (PII) out of
# Langfuse; the redacted text is recorded as the input instead. The trace id
# is returned so the ground-truth score can be attached after the fact.
@observe(name=f"{SERVICE}.{FEATURE}.check", capture_input=False)
def check_transaction(txn: dict, prompt_version: str):
    transaction_text = redact(txn)
    langfuse.update_current_span(input=transaction_text)
    prediction = classify(transaction_text, prompt_version)
    trace_id = langfuse.get_current_trace_id()
    return prediction, trace_id


def run_batch(items: list[dict], prompt_version: str) -> None:
    correct = 0
    for txn in items:
        with propagate_attributes(
            user_id=hash_user_id(txn["customer_email"]),
            session_id=f"batch-{RELEASE}-{prompt_version}",
            version=prompt_version,
            tags=[FEATURE, f"prompt:{prompt_version}"],
            metadata={
                "tenant_id": tenant_id(txn["bank"]),
                "txn_id": txn["txn_id"],
                "prompt_version": prompt_version,
            },
            trace_name=f"{SERVICE}.{FEATURE}",
        ):
            prediction, trace_id = check_transaction(txn, prompt_version)

        is_correct = prediction == txn["label"]
        correct += is_correct

        langfuse.create_score(
            trace_id=trace_id,
            name="correct",
            value=1 if is_correct else 0,
            data_type="BOOLEAN",
            comment=f"predicted={prediction} label={txn['label']}",
        )

        print(f"{txn['txn_id']}: predicted={prediction:<8} label={txn['label']:<6} "
              f"{'OK' if is_correct else 'WRONG'}")

    print(f"\nPrompt {prompt_version}: {correct}/{len(items)} correct")
    # Spans are sent in the background; flush before the script exits or the
    # last traces are lost.
    get_client().flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt-version", choices=PROMPTS, default="v1")
    args = parser.parse_args()
    run_batch(load_transactions(), args.prompt_version)
