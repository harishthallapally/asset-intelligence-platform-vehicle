"""
POC-08 — AI Operations Copilot: the LLM explanation layer.

Per requirements §12.1, the LLM must NEVER compute risk/health/anomaly itself:

    User -> Copilot -> Tool/API Layer -> Operational Data -> ML/Rules
         -> Structured Result -> LLM -> Explanation

Everything left of "Structured Result" already happened by step 6
(backend/repository.py assembling context from steps 3-5's engine outputs).
This module is only the last hop: turn that structured context into a
grounded natural-language explanation, under the guardrails in §12.3.

If ANTHROPIC_API_KEY isn't configured, `explain()` degrades to returning no
LLM text rather than failing the request — the structured context is already
useful on its own, and the Copilot's job is to add explanation on top of it,
not gate access to it.
"""

from __future__ import annotations

import json
import re

from backend.config import settings

SYSTEM_PROMPT = """You are the AI Operations Copilot for a QIS/swap-station asset \
intelligence platform (Phase 1 POC, per Circumcircle Innovations' requirements doc).

Your ONLY job is to explain, summarize, compare, and recommend using the structured \
JSON context you are given below. You never calculate, estimate, or infer a health \
score, anomaly score, risk percentage, priority, or likely issue yourself - those \
numbers are already computed by the platform's rules/ML engines and handed to you as \
data.

Guardrails - do not violate these:
- Use only the data in the JSON context. Never invent telemetry, events, signals, or \
scores that aren't present in it.
- Never claim a confirmed or guaranteed failure. Predictive risk is an early-warning \
estimate, not a certainty - preserve that distinction in your wording (e.g. "early \
signs suggest" rather than "this asset will fail").
- If the context doesn't contain what's needed to answer, say so plainly instead of \
guessing.
- When you cite a number or signal, name the field it came from (e.g. "anomaly_score: \
42, driven by rising charging duration") so the user can see the source data behind \
your answer.
- Be concise and operational - the audience is a field operations team, not a general \
chat user.
"""

# Matches this project's asset_id scheme (QIS-<station>-<dock>, e.g. QIS-001-05) and
# the requirements doc's own illustrative style (QIS-128), so a question can name an
# asset either way and still resolve against the real asset registry.
ASSET_ID_PATTERN = re.compile(r"QIS-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", re.IGNORECASE)


def extract_asset_ids(question: str, known_asset_ids: list[str]) -> list[str]:
    """
    Find any known asset_id mentioned in a free-text question. Matches
    case-insensitively against the real asset registry so a question that
    names an asset that doesn't exist is simply not matched (no guessing).
    """
    known = {asset_id.upper(): asset_id for asset_id in known_asset_ids}
    mentioned = {m.group(0).upper() for m in ASSET_ID_PATTERN.finditer(question)}
    return [known[token] for token in mentioned if token in known]


def explain(question: str, context: dict) -> dict:
    """
    Returns {"answer": str | None, "llm_used": bool, "error": str | None}.

    `answer` is None (not an exception) whenever the LLM isn't configured or
    the call fails — the caller already has `context` to fall back on, so a
    missing API key degrades the response rather than breaking it.
    """
    if not settings.anthropic_api_key:
        return {
            "answer": None,
            "llm_used": False,
            "error": "ANTHROPIC_API_KEY not configured - returning structured data only.",
        }

    import anthropic  # deferred import: module loads even without the SDK installed

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

    user_content = (
        f"Question: {question}\n\n"
        "Structured context (already computed by the platform's rules/ML engines):\n"
        f"{json.dumps(context, indent=2, default=str)}"
    )

    try:
        response = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": user_content}],
        )
    except Exception as exc:  # noqa: BLE001 - any SDK/API failure degrades, doesn't 500
        return {"answer": None, "llm_used": False, "error": f"Copilot LLM call failed: {exc}"}

    if response.stop_reason == "refusal":
        return {
            "answer": None,
            "llm_used": False,
            "error": "Copilot declined to answer this question.",
        }

    text = "".join(block.text for block in response.content if block.type == "text")
    return {"answer": text, "llm_used": True, "error": None}
