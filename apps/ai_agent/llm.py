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


def configured(provider: str | None = None) -> bool:
    provider = provider or settings.LLM_PROVIDER
    if provider == "openai":
        return bool(settings.OPENAI_API_KEY)
    if provider == "anthropic":
        return bool(settings.ANTHROPIC_API_KEY)
    if provider == "google":
        return bool(settings.GOOGLE_API_KEY)
    return False


def _openai(evidence_json: str, model: str | None = None) -> str | None:
    r = requests.post(
        "https://api.openai.com/v1/responses",
        headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}", "Content-Type": "application/json"},
        json={"model": model or settings.OPENAI_MODEL, "instructions": SYSTEM_PROMPT, "input": evidence_json,
              "max_output_tokens": 1200, "temperature": 0.2},
        timeout=settings.LLM_TIMEOUT_SECONDS)
    r.raise_for_status()
    data = r.json()
    parts = [c.get("text", "") for item in data.get("output", []) if item.get("type") == "message"
             for c in item.get("content", []) if c.get("type") == "output_text"]
    return "".join(parts) or None


def _anthropic(evidence_json: str, model: str | None = None) -> str | None:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": settings.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": model or settings.ANTHROPIC_MODEL, "max_tokens": 1200, "system": SYSTEM_PROMPT,
              "messages": [{"role": "user", "content": evidence_json}]},
        timeout=settings.LLM_TIMEOUT_SECONDS)
    r.raise_for_status()
    blocks = r.json().get("content", [])
    return "".join(b.get("text", "") for b in blocks if b.get("type") == "text") or None


def _google(evidence_json: str, model: str | None = None) -> str | None:
    model = model or settings.GOOGLE_MODEL
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": settings.GOOGLE_API_KEY, "Content-Type": "application/json"},
        json={"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
              "contents": [{"role": "user", "parts": [{"text": evidence_json}]}],
              "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2,
                                   "maxOutputTokens": 1200}},
        timeout=settings.LLM_TIMEOUT_SECONDS)
    r.raise_for_status()
    candidates = r.json().get("candidates", [])
    if not candidates:
        return None
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(part.get("text", "") for part in parts if isinstance(part, dict)) or None


def complete(evidence: dict, provider: str | None = None, model: str | None = None) -> str | None:
    provider = provider or settings.LLM_PROVIDER
    if not configured(provider):
        return None
    payload = json.dumps({"evidence": evidence}, default=str)
    try:
        if provider == "openai":
            return _openai(payload, model)
        if provider == "anthropic":
            return _anthropic(payload, model)
        if provider == "google":
            return _google(payload, model)
        return None
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("LLM call failed (%s); using template", exc.__class__.__name__)
        return None
