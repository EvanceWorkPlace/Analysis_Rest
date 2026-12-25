"""Deriv historical candles over the public WebSocket market-data API."""
import json
from urllib.parse import urlencode

import pandas as pd
import websocket
from django.conf import settings

from apps.analysis.config import DERIV_PAIRS, TIMEFRAME_MINUTES
from apps.market_data.app_id import is_valid_deriv_app_id
from apps.market_data.services.catalog import SYMBOL_CACHE_KEY
from .twelvedata import ProviderError


class DerivProvider:
    name = "deriv"
    url = "wss://ws.derivws.com/websockets/v3"

    def __init__(self, app_id: str | None = None, timeout: int | None = None):
        configured_app_id = settings.DERIV_APP_ID if app_id is None else app_id
        self.app_id = str(configured_app_id).strip()
        self.timeout = timeout or settings.DERIV_TIMEOUT_SECONDS
        if not self.app_id:
            raise ProviderError("DERIV_APP_ID is not set.")
        if not is_valid_deriv_app_id(self.app_id):
            raise ProviderError("DERIV_APP_ID must match the App ID shown in Deriv's developer dashboard.")

    def fetch(self, pair: str, timeframe: str, outputsize: int = 500) -> pd.DataFrame:
        from django.core.cache import cache

        dynamic_symbols = cache.get(SYMBOL_CACHE_KEY, [])
        if pair not in DERIV_PAIRS and pair not in dynamic_symbols:
            raise ProviderError(f"Unsupported Deriv symbol {pair}.")
        if timeframe not in TIMEFRAME_MINUTES:
            raise ProviderError(f"Unsupported timeframe {timeframe}.")
        request = {
            "ticks_history": pair,
            "adjust_start_time": 1,
            "count": min(max(int(outputsize), 1), 5000),
            "end": "latest",
            "style": "candles",
            "granularity": TIMEFRAME_MINUTES[timeframe] * 60,
        }
        socket = None
        try:
            socket = websocket.create_connection(
                f"{self.url}?{urlencode({'app_id': self.app_id})}", timeout=self.timeout)
            self._authorize_if_configured(socket)
            payload = self._request(socket, request, 2)
            return self.parse(payload, timeframe)
        except ProviderError:
            raise
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            detail = f"HTTP {status}" if status else exc.__class__.__name__
            raise ProviderError(f"Deriv market-data request failed ({detail}).") from None
        finally:
            if socket is not None:
                socket.close()

    def fetch_symbols(self) -> list[dict]:
        """Fetch Deriv's active symbol catalogue; secret material is never returned or logged."""
        socket = None
        try:
            socket = websocket.create_connection(
                f"{self.url}?{urlencode({'app_id': self.app_id})}", timeout=self.timeout)
            self._authorize_if_configured(socket)
            payload = self._request(socket, {"active_symbols": "brief", "product_type": "basic"}, 2)
            rows = payload.get("active_symbols", [])
            if not isinstance(rows, list) or not rows:
                raise ProviderError("Deriv returned an empty market catalogue.")
            return [{key: row.get(key) for key in (
                "symbol", "display_name", "market_display_name", "submarket_display_name", "exchange_is_open")}
                    for row in rows if isinstance(row, dict) and row.get("symbol")]
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(f"Deriv market catalogue unavailable ({exc.__class__.__name__}).") from None
        finally:
            if socket is not None:
                socket.close()

    def _authorize_if_configured(self, socket):
        if settings.DERIV_API_KEY:
            self._request(socket, {"authorize": settings.DERIV_API_KEY}, 1)

    @staticmethod
    def _request(socket, payload: dict, request_id: int) -> dict:
        socket.send(json.dumps({**payload, "req_id": request_id}))
        while True:
            response = json.loads(socket.recv())
            if response.get("req_id") != request_id:
                continue
            if response.get("error"):
                raise ProviderError("Deriv rejected the authenticated market-data request.")
            return response

    @staticmethod
    def parse(payload: dict, timeframe: str, now: pd.Timestamp | None = None) -> pd.DataFrame:
        rows = payload.get("candles")
        if payload.get("error") or not rows:
            raise ProviderError("Deriv returned no candle data.")
        frame = pd.DataFrame(rows)
        if "epoch" not in frame:
            raise ProviderError("Deriv candle response has no timestamp.")
        frame["time"] = pd.to_datetime(frame["epoch"], unit="s", utc=True)
        for column in ("open", "high", "low", "close"):
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        if "volume" in frame:
            frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce").fillna(0)
        else:
            frame["volume"] = 0
        frame = frame.set_index("time")[["open", "high", "low", "close", "volume"]].sort_index()
        frame = frame[~frame.index.duplicated(keep="last")].dropna(subset=["open", "high", "low", "close"])
        now = now or pd.Timestamp.now(tz="UTC")
        closed = frame.index + pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe]) <= now
        return frame[closed]
