from apps.analysis.explain import build_evidence, parse_llm_json, template_explanation
from apps.signals.models import Signal
from . import llm


def explain_signal(signal: Signal, refresh: bool = False, llm_provider: str | None = None,
                   llm_model: str | None = None) -> dict:
    """Cached explanation. LLM text only when configured AND valid; otherwise the deterministic template."""
    user_specific = llm_provider is not None
    if signal.explanation and not refresh and not user_specific:
        return {"explanation": signal.explanation, "source": signal.explanation_source}
    sig = signal.evidence
    ml, history = sig.get("ml"), sig.get("history")
    result, source = None, "template"
    provider = llm_provider
    if llm.configured(provider):
        parsed = parse_llm_json(llm.complete(build_evidence(sig, ml, history), provider, llm_model))
        if parsed:
            result, source = parsed, "llm"
    if result is None:
        result = template_explanation(sig, ml, history)
    if not user_specific:
        signal.explanation, signal.explanation_source = result, source
        signal.save(update_fields=["explanation", "explanation_source"])
    return {"explanation": result, "source": source}
