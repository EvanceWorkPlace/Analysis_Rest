"""
Minimal LLM client over plain HTTPS (no SDK dependency). Returns text, or None on ANY failure so the
caller falls back to the deterministic explanation. Secrets come from settings/env only.
"""
import json
import logging

import requests
from django.conf import settings

from apps.analysis.explain import SYSTEM_PROMPT

log = logging.getLogger(__name__)


def configured() -> bool:
    if settings.LLM_PROVIDER == "openai":
        return bool(settings.OPENAI_API_KEY)
    if settings.LLM_PROVIDER == "anthropic":
        return bool(settings.ANTHROPIC_API_KEY)
    return False


def _openai(evidence_json: str) -> str | None:
    r = requests.post(
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"},
        json={"model": settings.OPENAI_MODEL, "instructions": SYSTEM_PROMPT, "input": evidence_json,
              "max_output_tokens": 1200, "temperature": 0.2},
        timeout=settings.LLM_TIMEOUT_SECONDS)
    r.raise_for_status()
    data = r.json()
    parts = [c.get("text", "") for item in data.get("output", []) if item.get("type") == "message"
             for c in item.get("content", []) if c.get("type") == "output_text"]
    return "".join(parts) or None


def _anthropic(evidence_json: str) -> str | None:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": settings.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": settings.ANTHROPIC_MODEL, "max_tokens": 1200, "system": SYSTEM_PROMPT,
              "messages": [{"role": "user", "content": evidence_json}]},
        timeout=settings.LLM_TIMEOUT_SECONDS)
    r.raise_for_status()
    blocks = r.json().get("content", [])
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text") or None


def complete(evidence: dict) -> str | None:
    if not configured():
        return None
    payload = json.dumps({"evidence": evidence}, default=str)
    try:
        return _openai(payload) if settings.LLM_PROVIDER == "openai" else _anthropic(payload)
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("LLM call failed (%s); using template", exc.__class__.__name__)
        return None
