# ScalpScanner

[![tests](https://github.com/ItsMi123/ScalpScannerAI-v1/actions/workflows/tests.yml/badge.svg)](https://github.com/ItsMi123/ScalpScannerAI-v1/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-async-009688)
![License](https://img.shields.io/badge/license-MIT-green)

Скринер USDT-фьючерсов Bybit со сканером торговых сигналов, графиками и честным бэктестом стратегий.
*Bybit USDT-perpetuals screener with a strategy signal scanner, charts and a realistic backtester.*

Сервис **только показывает сигналы** — сделок не открывает.

![Скринер](docs/screenshots/screener.jpg)

## Возможности

- **Скринер** — все USDT-фьючерсы Bybit (850+): цена, изменение за 1ч/24ч, оборот, волатильность, фандинг, открытый интерес. Обновление каждые 5 секунд, сортировка и фильтры.
- **Сканер сигналов** — на закрытии каждой свечи проверяет топ ликвидных монет по стратегиям; сигналы приходят в интерфейс по WebSocket и в Telegram.
- **График** — свечи, EMA стратегии и отметки её сделок на истории (lightweight-charts).
- **Бэктест** — в интерфейсе и из консоли: комиссии, проскальзывание, размер позиции от риска, кривая капитала, выгрузка сделок в CSV.
- **Одна реализация стратегии везде**: один и тот же класс `Strategy` работает в живом сканере, на графике и в бэктесте — результаты не расходятся.

| График | Бэктест |
|---|---|
| ![График](docs/screenshots/chart.jpg) | ![Бэктест](docs/screenshots/backtest.jpg) |

## Бэктест без самообмана

Движок специально сделан так, чтобы результат не получался «красивее» реального:

- стратегия видит только закрытые свечи — то же окно, что и живой сканер;
- вход по рынку на **открытии следующей свечи**, а не по цене закрытия сигнальной;
- комиссия на входе и выходе, проскальзывание на каждом исполнении;
- если внутри свечи задеты и стоп, и тейк — засчитывается стоп;
- если цена к моменту входа уже за стопом или тейком — сделка пропускается (биржа такой ордер не примет);
- отдельно считается результат **без комиссий** — он показывает, есть ли у стратегии преимущество само по себе.

### Результаты на реальной истории

BTC, ETH, SOL, BNB, AVAX · 1ч · 365 дней (дек 2025 – дек 2026) · риск 1% на сделку · комиссия 0,055% + проскальзывание 0,02%:

| Стратегия | Сделок | Прибыльных | Итог | Без комиссий | Profit factor |
|---|---:|---:|---:|---:|---:|
| `fakeout_ema` (логика первого бота) | 439 | 40,3% | −20,5% | −6,9% | 0,63 |
| `fakeout_ema_v2` | 339 | 30,4% | −15,9% | −4,6% | 0,69 |
| `ema_crossover` | 746 | 33,6% | −18,5% | −0,4% | 0,81 |

Ни одна из стратегий за этот год не дала преимущества — рынок за период упал примерно на 50%, а стратегии
в основном лонговые. Ради таких выводов бэктест и сделан: первый бот (`legacy_bots/`) торговал вживую
и уходил в минус, теперь видно почему — до реальных денег.

## Архитектура

```
Bybit REST ──► ScreenerService ──► /api/screener ──┐
           └─► SignalScanner ──► стратегии ────────┼─► WebSocket /ws/signals ─► браузер
                     │                             │
                     ├─► Redis Stream signals.raw ─┴─► Delivery / Execution воркеры
                     └─► Telegram
Bybit WS ──► ingest_worker ──► Redis Streams ──► scanner consumer ──┘
```

| Модуль | Что делает |
|---|---|
| `app/market` | публичные данные Bybit с кэшем истории на диске, скринер, сканер сигналов |
| `app/strategy` | интерфейс `Strategy`, стратегии и реестр с параметрами |
| `app/backtest` | движок бэктеста и консольная утилита |
| `app/api` | REST и WebSocket для интерфейса |
| `app/web` | интерфейс без сборки (HTML/CSS/JS) |
| `app/gateway`, `app/scanner`, `app/delivery`, `app/execution` | пайплайн на Redis Streams для масштабирования и доставки |

Стек: Python 3.11, FastAPI, asyncio, httpx, pandas, Redis Streams, PostgreSQL (SQLAlchemy async), Docker, GitHub Actions.

## Запуск

### Docker

```bash
cp backend/.env.example backend/.env   # по желанию: TG_BOT_TOKEN и TG_CHAT_ID
docker compose up -d api redis
```
Откройте http://localhost:8000.

### Локально

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```
На Windows то же самое делает `scripts\run_screener.bat`.

Redis и Postgres для скринера не обязательны: без Redis сигналы идут только в интерфейс и Telegram.

## Бэктест из консоли

```bash
cd backend
python -m app.backtest.cli --symbols BTCUSDT,ETHUSDT,SOLUSDT --interval 60 --days 365 --strategy fakeout_ema
python -m app.backtest.cli --symbols BTCUSDT --strategy fakeout_ema_v2 --param rr=2.5 --param max_stop_pct=1.5
```
История свечей кэшируется в `backend/data/klines`, сделки сохраняются в `backend/data/backtests`.

## Своя стратегия

1. Класс-наследник `Strategy` в `backend/app/strategy/` с методом `evaluate(symbol, timeframe, candles) -> Signal | None`.
2. Запись в `backend/app/strategy/registry.py` с параметрами.

Стратегия сразу появится в сканере, на графике и в бэктесте, а её параметры — в форме бэктеста.

## Тесты

```bash
cd backend && python -m pytest -q
```
Тесты работают без интернета: Bybit подменяется фейковым транспортом (`tests/fake_bybit.py`).
В CI они запускаются на каждый push.

## Настройки

Все настройки — в `backend/.env` (пример: `backend/.env.example`). Основные:

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `SCAN_INTERVAL` | `60` | таймфрейм сканера: 5, 15, 30, 60, 240, D |
| `SCAN_TOP_N` | `30` | сколько самых ликвидных монет сканировать |
| `SCAN_MIN_TURNOVER_USD` | `10000000` | минимальный оборот за 24ч |
| `SCAN_STRATEGIES` | все три | какие стратегии включены |
| `TG_BOT_TOKEN`, `TG_CHAT_ID` | — | уведомления о сигналах в Telegram |

## Дорожная карта

- [x] Скринер, сканер сигналов, графики, бэктест
- [ ] Шорт-версии стратегий и фильтр режима рынка
- [ ] Walk-forward оптимизация параметров
- [ ] Миграции БД (Alembic)
- [ ] Автоторговля для пользователей — см. [docs/roadmap](docs/roadmap/roadmap.md)

---

Проект учебный. Сигналы и результаты бэктеста — инструмент анализа, а не инвестиционная рекомендация.

Лицензия: [MIT](LICENSE)
