import pandas as pd
from django.db import transaction

from apps.analysis.features import clean_candles
from ..models import Candle


def load_candles(pair: str, timeframe: str, limit: int | None = None, since=None, until=None) -> pd.DataFrame:
    """Candles as a float DataFrame indexed by UTC bar-open time (oldest first)."""
    qs = Candle.objects.filter(pair=pair, timeframe=timeframe)
    if since is not None:
        qs = qs.filter(timestamp__gte=since)
    if until is not None:
        qs = qs.filter(timestamp__lte=until)
    if limit:
        rows = list(qs.order_by("-timestamp").values_list("timestamp", "open", "high", "low", "close", "volume")[:limit])[::-1]
    else:
        rows = list(qs.order_by("timestamp").values_list("timestamp", "open", "high", "low", "close", "volume"))
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                            index=pd.DatetimeIndex([], tz="UTC", name="time"))
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"]).set_index("time")
    return clean_candles(df.astype(float))


def save_candles(pair: str, timeframe: str, df: pd.DataFrame, source: str) -> int:
    """Insert new candles; existing (pair, timeframe, timestamp) rows are left untouched."""
    df = clean_candles(df)
    objs = [Candle(pair=pair, timeframe=timeframe, timestamp=ts.to_pydatetime(), source=source,
                   open=round(float(r.open), 8), high=round(float(r.high), 8), low=round(float(r.low), 8),
                   close=round(float(r.close), 8), volume=round(float(r.volume), 4))
            for ts, r in df.iterrows()]
    before = Candle.objects.filter(pair=pair, timeframe=timeframe).count()
    with transaction.atomic():
        Candle.objects.bulk_create(objs, batch_size=1000, ignore_conflicts=True)
    return Candle.objects.filter(pair=pair, timeframe=timeframe).count() - before


def latest_timestamp(pair: str, timeframe: str):
    row = Candle.objects.filter(pair=pair, timeframe=timeframe).order_by("-timestamp").values_list("timestamp", flat=True).first()
    return row
