"""
Twelve Data provider. Fixes versus the original client:
  * requests ``timezone=UTC`` and stores timezone-aware UTC (the original parsed naive local times)
  * sorts oldest-first and DROPS the still-forming bar, so only closed candles are ever stored
  * honours the provider's per-minute limit and surfaces API errors instead of returning silently
  * never fabricates data: on any failure it raises
"""
import time

import pandas as pd
import requests
from django.conf import settings

from apps.analysis.config import TIMEFRAME_MINUTES

INTERVALS = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1day"}


class ProviderError(RuntimeError):
    pass


class TwelveDataProvider:
    name = "twelvedata"
    _calls: list = []          # timestamps of recent calls (process-wide)

    def __init__(self, api_key=None, base_url=None, max_per_min=None):
        self.api_key = api_key or settings.TWELVE_DATA_API_KEY
        self.base_url = (base_url or settings.TWELVE_DATA_BASE_URL).rstrip("/")
        self.max_per_min = max_per_min or settings.TWELVE_DATA_MAX_PER_MIN
        if not self.api_key:
            raise ProviderError("TWELVE_DATA_API_KEY is not set.")

    def _throttle(self):
        now = time.monotonic()
        TwelveDataProvider._calls = [t for t in TwelveDataProvider._calls if now - t < 60]
        if len(TwelveDataProvider._calls) >= self.max_per_min:
            time.sleep(60 - (now - TwelveDataProvider._calls[0]) + 0.5)
        TwelveDataProvider._calls.append(time.monotonic())

    def fetch(self, pair: str, timeframe: str, outputsize: int = 500, end_date: str | None = None) -> pd.DataFrame:
        if timeframe not in INTERVALS:
            raise ProviderError(f"Unsupported timeframe {timeframe}")
        params = {"symbol": pair, "interval": INTERVALS[timeframe], "outputsize": min(int(outputsize), 5000),
                  "timezone": "UTC", "order": "ASC", "apikey": self.api_key}
        if end_date:
            params["end_date"] = end_date
        self._throttle()
        try:
            resp = requests.get(f"{self.base_url}/time_series", params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise ProviderError(f"Request failed for {pair} {timeframe}: {exc}") from exc
        return self.parse(payload, timeframe)

    @staticmethod
    def parse(payload: dict, timeframe: str, now: pd.Timestamp | None = None) -> pd.DataFrame:
        if payload.get("status") == "error" or "values" not in payload:
            raise ProviderError(payload.get("message", "Unexpected provider response"))
        df = pd.DataFrame(payload["values"])
        if df.empty:
            raise ProviderError("Provider returned no candles")
        df["time"] = pd.to_datetime(df["datetime"], utc=True)
        for col in ("open", "high", "low", "close"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df["volume"] = pd.to_numeric(df.get("volume", 0), errors="coerce").fillna(0)
        df = df.set_index("time")[["open", "high", "low", "close", "volume"]].sort_index()
        df = df[~df.index.duplicated(keep="last")].dropna(subset=["open", "high", "low", "close"])
        now = now or pd.Timestamp.now(tz="UTC")
        closed = (df.index + pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe])) <= now
        return df[closed]


def get_provider():
    if settings.FOREX_DATA_PROVIDER == "twelvedata":
        return TwelveDataProvider()
    raise ProviderError(f"Unknown provider {settings.FOREX_DATA_PROVIDER}")
