import hashlib
import hmac
import json
import time

import httpx


class BybitTradingClient:
    def __init__(self, api_key: str, api_secret: str, base_url: str = "https://api.bybit.com"):
        self._api_key = api_key
        self._api_secret = api_secret
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def close(self) -> None:
        await self._client.aclose()

    def _sign(self, timestamp: str, recv_window: str, payload: str) -> str:
        raw = f"{timestamp}{self._api_key}{recv_window}{payload}"
        return hmac.new(
            self._api_secret.encode(), raw.encode(), hashlib.sha256
        ).hexdigest()

    async def place_market_order(
        self,
        symbol: str,
        side: str,
        qty: float,
        stop_loss: float,
        take_profit: float,
        category: str = "linear",
    ) -> dict:
        body = {
            "category": category,
            "symbol": symbol,
            "side": side,
            "orderType": "Market",
            "qty": str(qty),
            "stopLoss": str(stop_loss),
            "takeProfit": str(take_profit),
        }
        payload = json.dumps(body)

        timestamp = str(int(time.time() * 1000))
        recv_window = "5000"
        signature = self._sign(timestamp, recv_window, payload)

        headers = {
            "X-BAPI-API-KEY": self._api_key,
            "X-BAPI-SIGN": signature,
            "X-BAPI-TIMESTAMP": timestamp,
            "X-BAPI-RECV-WINDOW": recv_window,
            "Content-Type": "application/json",
        }

        resp = await self._client.post("/v5/order/create", content=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        if data.get("retCode") != 0:
            raise RuntimeError(f"Bybit order error: {data.get('retMsg')} (code {data.get('retCode')})")
        return data["result"]
