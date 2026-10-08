import pandas as pd
from django.conf import settings
from django.utils import timezone

from apps.analysis import ml
from apps.analysis.backtest import label_outcomes
from apps.analysis.config import SignalConfig
from apps.market_data.services.pipeline import InsufficientData, build_evaluated
from ..models import ModelVersion


def train_model(pairs: list[str], timeframe: str, max_bars: int = 40000) -> ModelVersion:
    cfg = SignalConfig()
    frames, used, skipped = [], [], {}
    for pair in pairs:
        try:
            ev = build_evaluated(pair, timeframe, cfg, max_bars=max_bars)
        except InsufficientData as exc:
            skipped[pair] = str(exc)
            continue
        frames.append(ml.build_dataset(ev, label_outcomes(ev, pair, cfg)))
        used.append(pair)
    name = f"{timeframe}-{timezone.now():%Y%m%d-%H%M%S}"
    if not frames:
        return ModelVersion.objects.create(name=name, timeframe=timeframe, pairs=[], report={
            "approved": False, "reasons": ["No pair had enough stored candles."], "skipped": skipped})
    data = pd.concat(frames).sort_index()
    artifact, report = ml.train(data, timeframe, cfg.max_hold_bars)
    report["skipped"] = skipped
    mv = ModelVersion(name=name, timeframe=timeframe, pairs=used, report=report, approved=bool(report["approved"]))
    if artifact is not None:
        settings.ML_MODEL_DIR.mkdir(parents=True, exist_ok=True)
        mv.file_name = f"{name}.joblib"
        mv.sha256 = ml.dump_artifact(artifact, settings.ML_MODEL_DIR / mv.file_name)
        mv.threshold = artifact["threshold"]
    if mv.approved:
        ModelVersion.objects.filter(timeframe=timeframe, active=True).update(active=False)
        mv.active = True
    mv.save()
    return mv
