import sys
import os
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
import pandas as pd
from datetime import datetime
from dotenv import load_dotenv

from exchange.bybit_client import BybitClient
from utils.dataframe import candles_to_dataframe
from indicators.ema import calculate_ema

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

SCAN_INTERVAL_SECONDS = 300

TG_TOKEN = os.environ["TG_TOKEN"]
TG_CHAT_ID = os.environ["TG_CHAT_ID"]
BYBIT_API_KEY = os.environ["BYBIT_API_KEY"]
BYBIT_API_SECRET = os.environ["BYBIT_API_SECRET"]

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "AVAXUSDT"]

QTY = {
    "BTCUSDT": 0.003,
    "ETHUSDT": 0.03,
    "SOLUSDT": 3.0,
    "BNBUSDT": 0.3,
    "AVAXUSDT": 3.0,
}

cooldowns = {sym: 0 for sym in SYMBOLS}


def send_telegram(message):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TG_CHAT_ID, "text": message, "parse_mode": "HTML"}, timeout=15)
    except Exception:
        pass


def main():
    client = BybitClient(api_key=BYBIT_API_KEY, api_secret=BYBIT_API_SECRET)

    send_telegram("БОТ ЛОЖНЫХ ПРОБОЕВ (FAKEOUT) ЗАПУЩЕН")
    print("БОТ ЗАПУЩЕН")

    try:
        while True:
            now = datetime.now()
            current_time = time.time()

            for symbol in SYMBOLS:
                if current_time < cooldowns[symbol]:
                    continue

                try:
                    candles = client.get_klines(symbol=symbol, interval="60", limit=200)
                    if not candles or len(candles) < 2:
                        continue

                    df = candles_to_dataframe(candles)
                    df["EMA_21"] = calculate_ema(df, 21)
                    df["EMA_100"] = calculate_ema(df, 100)

                    last_closed_candle = df.iloc[-2]

                    close = float(last_closed_candle["close"])
                    low = float(last_closed_candle["low"])
                    ema21 = float(last_closed_candle["EMA_21"])
                    ema100 = float(last_closed_candle["EMA_100"])

                    if pd.isna(ema21) or pd.isna(ema100):
                        continue

                    entry = None

                    if ema21 > ema100:
                        if low <= ema100 * 0.998:
                            if close > ema100:
                                entry = close

                    if entry and symbol in QTY:
                        sl = round(low * 0.998, 4)
                        tp = round(entry * 1.012, 4)

                        try:
                            client.place_order(
                                symbol=symbol,
                                side="Buy",
                                qty=QTY[symbol],
                                stop_loss=sl,
                                take_profit=tp,
                            )

                            msg = (
                                f"СБРОС ЛИКВИДНОСТИ: {symbol}\n"
                                f"Тень была: {low:.2f} (EMA: {ema100:.2f})\n"
                                f"Entry: {entry:.2f}\n"
                                f"TP: {tp:.2f}\n"
                                f"SL: {sl:.2f}"
                            )
                            send_telegram(msg)
                            print(f"[{now.strftime('%H:%M:%S')}] КУПИЛ {symbol}")

                            cooldowns[symbol] = current_time + 21600

                        except Exception as e:
                            print(f"Ошибка {symbol}: {e}")

                except Exception:
                    pass

                time.sleep(1.5)

            time.sleep(SCAN_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        print("Остановлено.")
        send_telegram("БОТ ОСТАНОВЛЕН")
    finally:
        client.close()


if __name__ == "__main__":
    main()
