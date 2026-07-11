# ScalpScannerAI Domain Model

**Version:** 1.0 (Draft)

**Status:** In Progress

---

# 1. Назначение

Domain Model определяет основные сущности платформы ScalpScannerAI.

Все сервисы системы используют единую модель данных.

Это гарантирует, что Scanner, AI, Replay, API, база данных и интерфейс работают с одинаковыми объектами.

---

# 2. Основные домены

Платформа разделена на несколько предметных областей.

## Market Domain

Отвечает за получение и хранение рыночных данных.

Сущности:

- Exchange
- Market
- Symbol
- Trade
- OrderBook
- OrderBookLevel
- Candle
- Funding
- OpenInterest

---

## Analysis Domain

Отвечает за анализ рынка.

Сущности:

- MarketEvent
- Signal
- AIAnalysis
- LiquidityZone
- Imbalance
- Iceberg
- Spoofing
- Absorption

---

## Trading Domain

Отвечает за торговую логику.

Сущности:

- Strategy
- Position
- Order
- RiskRule

---

## User Domain

Отвечает за пользователей.

Сущности:

- User
- Workspace
- Settings
- Notification

---

## Replay Domain

Отвечает за исторические данные.

Сущности:

- ReplaySession
- ReplayFrame
- ReplayEvent

---

# 3. Основные сущности

## Exchange

Описание:

Криптовалютная биржа.

Примеры:

- Bybit
- Binance
- OKX

---

## Market

Описание:

Торговый рынок конкретной биржи.

Пример:

BTCUSDT

---

## Symbol

Описание:

Торговый инструмент.

Например:

BTCUSDT

ETHUSDT

SOLUSDT

---

## Trade

Описание:

Одна исполненная сделка.

Источник:

WebSocket биржи.

---

## OrderBook

Описание:

Текущее состояние стакана.

---

## OrderBookLevel

Описание:

Один уровень стакана.

Содержит:

- цену
- объем
- сторону (Bid / Ask)

---

## Candle

Описание:

Свеча определенного таймфрейма.

---

## Funding

Описание:

Funding Rate.

---

## OpenInterest

Описание:

Открытый интерес.

---

## MarketEvent

Описание:

Любое важное событие рынка.

Например:

- крупная сделка
- исчезновение ликвидности
- айсберг
- спуфинг

---

## Signal

Описание:

Торговый сигнал.

Создается Strategy Engine.

---

## AIAnalysis

Описание:

Заключение AI.

Содержит:

- вероятность
- причины
- уровень риска

---

## Strategy

Описание:

Правила формирования сигналов.

---

## Position

Описание:

Открытая позиция пользователя.

---

## Order

Описание:

Заявка пользователя.

---

## RiskRule

Описание:

Правила управления рисками.

---

## User

Описание:

Пользователь платформы.

---

## Workspace

Описание:

Настройки рабочего пространства пользователя.

---

## Notification

Описание:

Любое уведомление.

---

## ReplaySession

Описание:

История воспроизведения рынка.

---

## ReplayFrame

Описание:

Один кадр Replay.

---

## ReplayEvent

Описание:

Событие во время воспроизведения.
