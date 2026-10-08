"""TEST FIXTURES ONLY. Synthetic random-walk candles used to exercise code paths.

These are never imported by application code and are never shown in the dashboard.
They exist so tests can run without network access or a data licence.
"""
import numpy as np
import pandas as pd


def synthetic_candles(n=14400, seed=1, start="2025-01-06 00:00", freq="15min", vol=0.0006, p0=18.5):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n, freq=freq, tz="UTC")
    close = p0 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    open_ = np.r_[p0, close[:-1]]
    wick = np.abs(rng.normal(0, vol * 0.6, n)) * close
    df = pd.DataFrame({"open": open_, "high": np.maximum(open_, close) + wick,
                       "low": np.minimum(open_, close) - wick, "close": close, "volume": 1.0}, index=idx)
    dow, hr = df.index.dayofweek, df.index.hour
    closed = (dow == 5) | ((dow == 4) & (hr >= 22)) | ((dow == 6) & (hr < 22))
    df = df[~closed]
    df.index.name = "time"
    return df
