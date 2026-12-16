"""Проверка API скринера на поддельном Bybit (без интернета и без Redis)."""
import time

import pytest
from fastapi.testclient import TestClient

import app.main as main_mod
from app.market import bybit_public
from app.market.bybit_public import BybitPublic
from tests import fake_bybit


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(bybit_public, "DATA_DIR", tmp_path / "klines")

    class FakePublic(BybitPublic):
        def __init__(self, base_url):
            super().__init__(base_url, transport=fake_bybit.transport())

    monkeypatch.setattr(main_mod, "BybitPublic", FakePublic)
    # Redis в тестах нет — указываем заведомо закрытый порт, чтобы не ждать
    settings = main_mod.get_settings()
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(settings, "scan_enabled", False)
    # тесты не должны слать сообщения в настоящий Telegram из локального .env
    monkeypatch.setattr(settings, "tg_bot_token", "")
    monkeypatch.setattr(settings, "tg_chat_id", "")
    with TestClient(main_mod.app) as c:
        for _ in range(50):
            if c.get("/api/screener").json()["rows"]:
                break
            time.sleep(0.1)
        yield c


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "ScalpScanner" in r.text
    assert client.get("/app.js").status_code == 200


def test_screener_rows_only_usdt_sorted_by_turnover(client):
    data = client.get("/api/screener").json()
    syms = [r["symbol"] for r in data["rows"]]
    assert "BTCPERP" not in syms
    assert syms[0] == "BTCUSDT"
    row = data["rows"][0]
    assert row["change_1h_pct"] == pytest.approx((100 / 99 - 1) * 100)
    assert row["volatility_24h_pct"] == pytest.approx((110 - 95) / 95 * 100)


def test_strategies_listed(client):
    names = {s["name"] for s in client.get("/api/strategies").json()}
    assert {"fakeout_ema", "fakeout_ema_v2", "ema_crossover"} <= names


def test_manual_scan_and_signals(client):
    r = client.put("/api/scan/config", json={"interval": "60", "top_n": 4, "min_turnover_usd": 0,
                                             "strategies": ["fakeout_ema", "ema_crossover"]})
    assert r.status_code == 200
    res = client.post("/api/scan/run").json()
    assert res["status"]["last_scan_symbols"] >= 4
    sigs = client.get("/api/signals").json()["signals"]
    assert len(sigs) == len(res["new_signals"])
    # повторный скан той же свечи не дублирует сигналы
    assert client.post("/api/scan/run").json()["new_signals"] == []


def test_bad_scan_config_rejected(client):
    assert client.put("/api/scan/config", json={"interval": "7"}).status_code == 400
    assert client.put("/api/scan/config", json={"strategies": ["nope"]}).status_code == 400


def test_candles_with_strategy(client):
    r = client.get("/api/candles", params={"symbol": "ETHUSDT", "interval": "60", "strategy": "fakeout_ema"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["candles"]) == 1000
    assert set(data["emas"]) == {"EMA 21", "EMA 100"}
    assert data["metrics"] is not None
    times = [c["open_time"] for c in data["candles"]]
    assert times == sorted(times)
    assert times[-1] + 3_600_000 <= time.time() * 1000  # только закрытые свечи


def test_backtest_endpoint_and_cache(client, tmp_path):
    body = {"symbols": ["BTCUSDT", "SOLUSDT"], "interval": "60", "days": 60, "strategy": "fakeout_ema_v2"}
    r = client.post("/api/backtest", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["results"]) == 2
    bars = data["results"][0]["period"]["bars"]
    assert 60 * 24 - 2 <= bars <= 60 * 24
    assert (tmp_path / "klines" / "BTCUSDT_60.csv").exists()
    # второй запуск на больший период докачивает историю назад
    body["days"] = 90
    data2 = client.post("/api/backtest", json=body).json()
    assert data2["results"][0]["period"]["bars"] >= 90 * 24 - 2


def test_backtest_limits(client):
    r = client.post("/api/backtest", json={"symbols": ["BTCUSDT"], "interval": "1", "days": 365})
    assert r.status_code == 400
