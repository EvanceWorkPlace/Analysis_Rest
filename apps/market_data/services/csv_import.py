"""Import REAL historical candles from a CSV export (broker, Dukascopy, TrueFX, etc.)."""
import pandas as pd

from .repository import save_candles

TIME_NAMES = ("time", "timestamp", "datetime", "date", "gmt time", "local time")


def read_csv(path, tz: str = "UTC") -> pd.DataFrame:
    raw = pd.read_csv(path)
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    tcol = next((c for c in raw.columns if c in TIME_NAMES), None)
    missing = [c for c in ("open", "high", "low", "close") if c not in raw.columns]
    if tcol is None or missing:
        raise ValueError(f"CSV needs a time column and open/high/low/close (missing: {missing or 'time'})")
    t = pd.to_datetime(raw[tcol], errors="coerce", dayfirst=False)
    if t.dt.tz is None:
        t = t.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT")
    raw.index = t.dt.tz_convert("UTC")
    raw = raw[raw.index.notna()]
    if "volume" not in raw.columns:
        raw["volume"] = 0.0
    return raw[["open", "high", "low", "close", "volume"]]


def import_csv(path, pair: str, timeframe: str, tz: str = "UTC") -> int:
    return save_candles(pair, timeframe, read_csv(path, tz), source="csv")
