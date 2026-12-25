from django.conf import settings

from apps.analysis import ml
from ..models import ModelVersion

_cache: dict[int, dict] = {}


def active_model(timeframe: str):
    """(ModelVersion, artifact) for the active approved model, or (None, None). Never raises on a bad file."""
    mv = ModelVersion.objects.filter(timeframe=timeframe, active=True, approved=True).first()
    if mv is None or not mv.file_name:
        return None, None
    key = mv.id
    if key not in _cache:
        try:
            _cache[key] = ml.load_artifact(settings.ML_MODEL_DIR / mv.file_name, mv.sha256)
        except (OSError, ValueError):
            return None, None
    return mv, _cache[key]


def score_setup(ev, i: int, direction: int, timeframe: str, model_version: ModelVersion | None = None) -> dict:
    """Calibrated probability for the setup, or {'available': False}. Never fabricated."""
    mv = model_version
    if mv is not None and (not mv.approved or mv.timeframe != timeframe):
        return {"available": False}
    if mv is None:
        mv, art = active_model(timeframe)
    else:
        art = _cache.get(mv.id)
        if art is None:
            try:
                art = ml.load_artifact(settings.ML_MODEL_DIR / mv.file_name, mv.sha256)
                _cache[mv.id] = art
            except (OSError, ValueError):
                return {"available": False}
    if art is None or direction == 0:
        return {"available": False}
    row = ml.features_for_row(ev, i, direction)
    if row.isna().all(axis=None):
        return {"available": False}
    p = float(ml.predict_proba(art, row)[0])
    return {"available": True, "probability": round(p, 4), "threshold": art["threshold"],
            "passes_threshold": p >= art["threshold"], "model": mv.name,
            "test_auc": mv.report.get("test", {}).get("roc_auc")}
