"""
/copilot — POC-08 AI Operations Copilot.

Architecture per requirements §12.1:

    User -> Copilot -> Tool/API Layer -> Operational Data -> ML/Rules
         -> Structured Result -> LLM -> Explanation

`/copilot/context` is the "Tool/API Layer -> Structured Result" step — pure
data assembly from steps 3-5's engine outputs, no LLM involved. `/copilot/ask`
is step 7: it calls the same structured-context assembly, then passes the
result to Claude under the guardrails in §12.3 (ai/copilot/llm.py) to produce
the "Explanation" step. The LLM never sees raw telemetry and never computes a
score itself — it only explains numbers the rules/ML engines already produced.
"""

from __future__ import annotations

from fastapi import APIRouter

from ai.copilot.llm import explain, extract_asset_ids
from backend import repository
from backend.schemas import (
    CopilotAskRequest,
    CopilotAskResponse,
    CopilotContextRequest,
    CopilotContextResponse,
)

router = APIRouter(prefix="/copilot", tags=["copilot"])

# From requirements §11 Screen 5, for a chat UI to prefill as suggestions.
EXAMPLE_QUESTIONS = [
    "Which assets are likely to require attention today?",
    "Why is QIS-128 at risk?",
    "What are the top 5 critical stations?",
    "What changed in QIS-128 over the last 7 days?",
    "What should the field engineer check?",
    "Which assets are showing increasing charging time?",
]


@router.get("/example-questions", response_model=list[str])
def example_questions():
    return EXAMPLE_QUESTIONS


@router.post("/context", response_model=CopilotContextResponse)
def get_context(payload: CopilotContextRequest):
    """
    Returns the structured data needed to answer `question` — asset-scoped
    if `asset_id` is given, else a network-wide summary + top at-risk assets.
    Not a natural-language answer — this is the pre-LLM "tool layer" step;
    use /copilot/ask for an explained answer.
    """
    context = repository.get_copilot_context(
        payload.question, [payload.asset_id] if payload.asset_id else None
    )
    return {
        "question": payload.question,
        "asset_id": payload.asset_id,
        "context": context,
        "note": "Structured data only - see /copilot/ask for an LLM-explained answer.",
    }


@router.post("/ask", response_model=CopilotAskResponse)
def ask(payload: CopilotAskRequest):
    """
    Full Copilot flow: resolve which asset(s) the question is about (from
    `asset_id` if given, else scanned out of the question text against the
    real asset registry), assemble structured context exactly like
    /copilot/context, then ask Claude to explain it under the §12.3
    guardrails. If no ANTHROPIC_API_KEY is configured, `answer` is null and
    `context` is returned alone — never a 500.
    """
    if payload.asset_id:
        resolved_asset_ids = [payload.asset_id]
    else:
        resolved_asset_ids = extract_asset_ids(payload.question, repository.list_asset_ids())

    context = repository.get_copilot_context(payload.question, resolved_asset_ids)
    result = explain(payload.question, context)

    return {
        "question": payload.question,
        "resolved_asset_ids": resolved_asset_ids,
        "answer": result["answer"],
        "llm_used": result["llm_used"],
        "note": result["error"] or "Answer is grounded in the structured context returned here.",
        "context": context,
    }
