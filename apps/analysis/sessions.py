"""Forex session logic. All inputs are UTC; display helpers convert to SAST."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .config import DERIV_24_7_PAIRS, SAST_TZ, SESSIONS_UTC, SESSION_PRIOR

SAST = ZoneInfo(SAST_TZ)


def to_sast(ts) -> datetime:
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(SAST).to_pydatetime()


def format_sast(ts, fmt: str = "%Y-%m-%d %H:%M") -> str:
    return to_sast(ts).strftime(fmt) + " SAST"


def _in_session(hour: np.ndarray, start: int, end: int) -> np.ndarray:
    return (hour >= start) & (hour < end) if start < end else (hour >= start) | (hour < end)


def market_open_mask(index: pd.DatetimeIndex, pair: str | None = None) -> np.ndarray:
    """FX is open from Sunday 22:00 UTC until Friday 22:00 UTC."""
    if pair in DERIV_24_7_PAIRS:
        return np.ones(len(index), dtype=bool)
    dow, hour = index.dayofweek.to_numpy(), index.hour.to_numpy()
    return ((dow < 4) | ((dow == 4) & (hour < 22)) | ((dow == 6) & (hour >= 22)))


def session_labels(index: pd.DatetimeIndex, pair: str | None = None) -> np.ndarray:
    if pair in DERIV_24_7_PAIRS:
        return np.full(len(index), "Synthetic 24/7", dtype=object)
    hour = index.hour.to_numpy()
    act = {name: _in_session(hour, *hrs) for name, hrs in SESSIONS_UTC.items()}
    label = np.full(len(index), "Off-hours", dtype=object)
    label[act["Sydney"]] = "Sydney"
    label[act["Tokyo"]] = "Tokyo"
    label[act["New York"]] = "New York"
    label[act["London"]] = "London"
    label[act["Tokyo"] & act["London"]] = "Tokyo-London"
    label[act["London"] & act["New York"]] = "London-New York"
    label[~market_open_mask(index, pair)] = "Closed"
    return label


def rollover_mask(index: pd.DatetimeIndex, pair: str | None = None) -> np.ndarray:
    """Daily rollover window (21:00-23:00 UTC), when spreads typically widen."""
    if pair in DERIV_24_7_PAIRS:
        return np.zeros(len(index), dtype=bool)
    hour = index.hour.to_numpy()
    return (hour >= 21) & (hour < 23)


def session_quality(labels: np.ndarray) -> np.ndarray:
    return np.array([SESSION_PRIOR.get(x, 0.35) for x in labels], dtype=float)


def describe(ts=None) -> dict:
    """Session snapshot for one instant, with SAST clock times for the UI."""
    ts = pd.Timestamp(ts) if ts is not None else pd.Timestamp.now(tz="UTC")
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    idx = pd.DatetimeIndex([ts]).tz_convert("UTC")
    label = session_labels(idx)[0]
    return {
        "utc": ts.isoformat(),
        "sast": format_sast(ts, "%Y-%m-%d %H:%M:%S"),
        "session": label,
        "market_open": bool(market_open_mask(idx)[0]),
        "rollover": bool(rollover_mask(idx)[0]),
        "quality_prior": float(session_quality(np.array([label]))[0]),
    }


def session_windows_sast() -> dict:
    """Session hours converted to SAST (UTC+2) for display."""
    return {name: (f"{(s + 2) % 24:02d}:00", f"{(e + 2) % 24:02d}:00")
            for name, (s, e) in SESSIONS_UTC.items()}
