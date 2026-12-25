import pandas as pd
from django.conf import settings

from apps.analysis.config import TIMEFRAME_MINUTES
from apps.analysis.sessions import market_open_mask
from .repository import load_candles


def data_quality(pair: str, timeframe: str) -> dict:
    df = load_candles(pair, timeframe)
    step = pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    if df.empty:
        return {"pair": pair, "timeframe": timeframe, "count": 0, "usable": False, "stale": True}
    gaps = df.index.to_series().diff()
    real = (gaps > step * 3) & pd.Series(market_open_mask(df.index, pair), index=df.index) & \
           pd.Series(market_open_mask(pd.DatetimeIndex(df.index - gaps.fillna(step)), pair), index=df.index)
    # gaps spanning a weekend are normal; only report gaps whose both ends are inside market hours
    now = pd.Timestamp.now(tz="UTC")
    last_close = df.index[-1] + step
    age = (now - last_close) / step
    stale = bool(market_open_mask(pd.DatetimeIndex([now]), pair)[0] and age > settings.STALE_AFTER_BARS)
    return {
        "pair": pair, "timeframe": timeframe, "count": int(len(df)),
        "first": df.index[0].isoformat(), "last": df.index[-1].isoformat(),
        "suspicious_gaps": int(real.sum()), "age_in_bars": round(float(age), 2),
        "stale": stale, "usable": len(df) >= 300,
    }
