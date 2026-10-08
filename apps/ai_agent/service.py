from apps.analysis.explain import build_evidence, parse_llm_json, template_explanation
from apps.signals.models import Signal
from . import llm


def explain_signal(signal: Signal, refresh: bool = False) -> dict:
    """Cached explanation. LLM text only when configured AND valid; otherwise the deterministic template."""
    if signal.explanation and not refresh:
        return {"explanation": signal.explanation, "source": signal.explanation_source}
    sig = signal.evidence
    ml, history = sig.get("ml"), sig.get("history")
    result, source = None, "template"
    if llm.configured():
        parsed = parse_llm_json(llm.complete(build_evidence(sig, ml, history)))
        if parsed:
            result, source = parsed, "llm"
    if result is None:
        result = template_explanation(sig, ml, history)
    signal.explanation, signal.explanation_source = result, source
    signal.save(update_fields=["explanation", "explanation_source"])
    return {"explanation": result, "source": source}
