from pybit.unified_trading import HTTP


class BybitClient:
    def __init__(self, api_key: str, api_secret: str, testnet: bool = False):
        self.session = HTTP(
            testnet=testnet,
            api_key=api_key,
            api_secret=api_secret,
        )

    def get_klines(self, symbol: str, interval: str = "60", limit: int = 200):
        resp = self.session.get_kline(
            category="linear",
            symbol=symbol,
            interval=interval,
            limit=limit,
        )
        if resp.get("retCode") != 0:
            raise RuntimeError(f"Bybit get_kline error: {resp.get('retMsg')}")
        return resp["result"]["list"]

    def place_order(self, symbol: str, side: str, qty: float,
                     stop_loss: float = None, take_profit: float = None):
        params = {
            "category": "linear",
            "symbol": symbol,
            "side": side,
            "orderType": "Market",
            "qty": str(qty),
        }
        if stop_loss is not None:
            params["stopLoss"] = str(stop_loss)
        if take_profit is not None:
            params["takeProfit"] = str(take_profit)

        resp = self.session.place_order(**params)
        if resp.get("retCode") != 0:
            raise RuntimeError(f"Bybit place_order error: {resp.get('retMsg')}")
        return resp["result"]

    def close(self):
        pass
