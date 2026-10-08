from apps.analysis.backtest import label_outcomes
from apps.analysis.validation import confusion_matrix_from_labels
from apps.backtesting.services.runner import ALLOWED_PARAMS, make_config
from apps.market_data.services.pipeline import build_evaluated
from ..models import ValidationRun


def run_validation(pair, timeframe, params=None, date_from=None, date_to=None, user=None, max_bars=30000):
    params = params or {}
    cfg = make_config(params)
    ev = build_evaluated(pair, timeframe, cfg, max_bars=max_bars, since=date_from, until=date_to)
    labels = label_outcomes(ev, pair, cfg)
    cm = confusion_matrix_from_labels(ev, labels, cfg.target_rr)
    return ValidationRun.objects.create(
        user=user, pair=pair, timeframe=timeframe, bars=len(ev),
        period_from=ev.index[0].to_pydatetime(), period_to=ev.index[-1].to_pydatetime(),
        params={k: v for k, v in params.items() if k in ALLOWED_PARAMS},
        tp=cm["tp"], fp=cm["fp"], tn=cm["tn"], fn=cm["fn"], result=cm)
