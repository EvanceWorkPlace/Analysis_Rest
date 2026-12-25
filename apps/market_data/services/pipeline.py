"""Single entry point that turns stored candles into an evaluated feature frame."""
import pandas as pd

from apps.analysis.config import TIMEFRAME_MINUTES, SignalConfig, context_timeframes
from apps.analysis.features import build_features
from apps.analysis.signals import evaluate
from apps.market_data.providers.twelvedata import ProviderError, get_provider
from .repository import load_candles

MIN_BARS = 400


class InsufficientData(Exception):
    pass


def build_evaluated(pair: str, timeframe: str, cfg: SignalConfig | None = None, max_bars: int = 30000,
                    since=None, until=None, spread_pips: float | None = None) -> pd.DataFrame:
    cfg = cfg or SignalConfig()
    base = load_candles(pair, timeframe, limit=None if since is not None else max_bars, since=since, until=until)
    if len(base) < MIN_BARS:
        try:
            provider = get_provider(pair)
            source_hint = f"Fetch candles with `python manage.py ingest_candles --pairs {pair} --timeframes {timeframe} --outputsize 500`."
        except ProviderError as exc:
            source_hint = f"Market-data provider setup failed: {exc}"
        raise InsufficientData(
            f"{pair} {timeframe}: {len(base)} candles stored, need at least {MIN_BARS}. "
            f"{source_hint} For CSV data, use import_candles_csv.")
    base_min = TIMEFRAME_MINUTES[timeframe]
    htf = {}
    for tf in context_timeframes(timeframe):
        m = TIMEFRAME_MINUTES[tf]
        start = base.index[0] - pd.Timedelta(minutes=m * 260)          # warm-up for EMA200 etc.
        frame = load_candles(pair, tf, since=start.to_pydatetime(), until=until)
        if len(frame):
            htf[tf] = frame
    feats = build_features(base, pair, timeframe, htf, cfg)
    return evaluate(feats, pair, cfg, spread_pips=spread_pips)
