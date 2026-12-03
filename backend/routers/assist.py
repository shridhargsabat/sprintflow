"""AI writing-assistance endpoints (spelling/grammar proofreading)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

import auth
from models import ProofreadPayload, ProofreadResponse

router = APIRouter(prefix="/api")

SYSTEM_PROMPT = (
    "You are a proofreader. Fix spelling, grammar, and punctuation in the "
    "user's text. Preserve meaning, tone, formatting, line breaks, and any "
    "@mentions, URLs, or code. Return ONLY the corrected text, no "
    "explanations, no quotes."
)
IMPROVE_PROMPT = (
    "You are a writing coach. Rewrite the user's text for clarity, flow, "
    "and a professional tone. Fix spelling and grammar too. Preserve the "
    "meaning, key facts, names, @mentions, URLs, code, formatting, and "
    "line breaks. Do not add new information, do not omit details, do not "
    "change what the text is asking or stating. Return ONLY the rewritten "
    "text, no explanations, no quotes."
)
LLM_TIMEOUT_S = 20


def _proofread_via_llm(text: str, mode: str = "fix") -> str:
    api_key = os.environ.get("SPRINTFLOW_LLM_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=503, detail="Proofreading is not configured")
    base_url = os.environ.get("SPRINTFLOW_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("SPRINTFLOW_LLM_MODEL", "gpt-4o-mini")
    payload = json.dumps({
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": IMPROVE_PROMPT if mode == "improve" else SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
    }).encode()
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            # Go-relay requirements: bare-urllib UA trips Cloudflare 1010 and
            # the relay 400s chat calls without x-opencode-session. Harmless
            # to plain OpenAI (unknown headers are ignored).
            "User-Agent": "SprintFlow/1.0",
            "x-opencode-session": "sprintflow-proofread",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        raise HTTPException(status_code=502, detail="Proofreading service unavailable")
    try:
        corrected = data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, AttributeError):
        raise HTTPException(status_code=502, detail="Proofreading service unavailable")
    if not corrected:
        raise HTTPException(status_code=502, detail="Proofreading service unavailable")
    return corrected


@router.post("/assist/proofread", response_model=ProofreadResponse)
def proofread(
    payload: ProofreadPayload,
    _user: Dict[str, Any] = Depends(auth.get_current_user),
) -> ProofreadResponse:
    return ProofreadResponse(corrected=_proofread_via_llm(payload.text, payload.mode))
