"""Small server-side Deriv WebSocket client. Never logs request or response payloads."""
import json
from itertools import count
from urllib.parse import urlencode

import websocket
from django.conf import settings

from apps.market_data.app_id import is_valid_deriv_app_id


class DerivAPIError(RuntimeError):
    def __init__(self, code: str):
        self.code = code[:64] or "DerivError"
        super().__init__(self.code)


class DerivClient:
    def __init__(self, token: str | None = None):
        self.app_id = str(settings.DERIV_APP_ID).strip()
        if not is_valid_deriv_app_id(self.app_id):
            raise DerivAPIError("DerivAppIdNotConfigured")
        self.token = token
        self.timeout = settings.DERIV_TIMEOUT_SECONDS
        self.socket = None
        self._request_ids = count(1)

    def __enter__(self):
        try:
            self.socket = websocket.create_connection(
                f"wss://ws.derivws.com/websockets/v3?{urlencode({'app_id': self.app_id})}",
                timeout=self.timeout)
        except Exception as exc:
            raise DerivAPIError(f"DerivTransport{exc.__class__.__name__}") from None
        return self

    def __exit__(self, *_):
        if self.socket is not None:
            self.socket.close()
            self.socket = None

    def request(self, payload: dict) -> dict:
        if self.socket is None:
            raise DerivAPIError("DerivConnectionNotOpen")
        request_id = next(self._request_ids)
        request = {**payload, "req_id": request_id}
        try:
            self.socket.send(json.dumps(request))
            while True:
                response = json.loads(self.socket.recv())
                if response.get("req_id") != request_id:
                    continue
                if response.get("error"):
                    raise DerivAPIError(response["error"].get("code", "DerivRequestRejected"))
                return response
        except DerivAPIError:
            raise
        except Exception as exc:
            raise DerivAPIError(f"DerivTransport{exc.__class__.__name__}") from None

    def authorize(self) -> dict:
        if not self.token:
            raise DerivAPIError("DerivTokenMissing")
        return self.request({"authorize": self.token}).get("authorize", {})

    def balance(self) -> dict:
        return self.request({"balance": 1, "subscribe": 0}).get("balance", {})

    def proposal(self, *, symbol: str, contract_type: str, amount: float, currency: str,
                 duration: int, duration_unit: str) -> dict:
        return self.request({"proposal": 1, "amount": amount, "basis": "stake", "contract_type": contract_type,
                             "currency": currency, "duration": duration, "duration_unit": duration_unit,
                             "symbol": symbol}).get("proposal", {})

    def buy(self, proposal_id: str, price: float) -> dict:
        return self.request({"buy": proposal_id, "price": price}).get("buy", {})

    def open_contract(self, contract_id: str) -> dict:
        return self.request({"proposal_open_contract": 1, "contract_id": int(contract_id), "subscribe": 0})\
            .get("proposal_open_contract", {})

    def portfolio(self) -> list:
        return self.request({"portfolio": 1}).get("portfolio", {}).get("contracts", [])

    def sell(self, contract_id: str) -> dict:
        return self.request({"sell": int(contract_id), "price": 0}).get("sell", {})
