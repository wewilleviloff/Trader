# Bybit Automated Trading Bot

Автоматизированный торговый бот для фьючерсов Bybit (USDT Perpetual). Работает в режимах **testnet**, **demo** (виртуальные деньги, реальные данные) и **live**.

---

## Архитектура

```
bybit_bot/
  main.py              — главный цикл, оркестрация
  config.py            — все параметры (dataclass TradingConfig)
  market_data.py       — REST API Bybit (klines, tickers, orderbook, OI, баланс)
  websocket_client.py  — WebSocket (позиции, ордера в реальном времени)
  indicators.py        — технические индикаторы (EMA, RSI, MACD, ATR, ADX, VWAP, S/R)
  scanner.py           — динамический отбор пар + корреляционный фильтр
  strategy.py          — мультитаймфреймовая стратегия генерации сигналов
  order_manager.py     — размещение, модификация, закрытие ордеров
  position_manager.py  — трекинг позиций, trailing SL, partial TP, flip
  risk_manager.py      — расчёт размера позиции, лимиты
  trade_journal.py     — SQLite журнал сделок (trades.db)
  dashboard.py         — консольный дашборд (rich)
  logger.py            — структурированное логирование
```

---

## Стратегия

### Мультитаймфреймовый подход: 15M (тренд) → 1H (фон) → 5M (вход) → 1M (уточнение)

Бот использует 4 таймфрейма для принятия решения:

#### 1. Тренд (15M) — ОСНОВНОЙ
- **EMA9 > EMA21 + цена > EMA21** → long; **EMA9 < EMA21 + цена < EMA21** → short
- **ADX ≥ 20** — фильтр флэта
- **RSI** — не входить в overbought (>80) для long и oversold (<20) для short
- **MACD гистограмма** подтверждает направление → +0.1 к strength
- **RSI-дивергенция**: бычья усиливает long (+0.2), медвежья в long → отклонение

#### 2. Фоновый фильтр (1H)
- **EMA50/EMA200** определяют фоновый тренд
- Если 1H подтверждает направление 15M → +0.1 к strength
- Если 1H **противоречит** 15M → сделка отклоняется
- Если 1H неопределён — пропускаем без штрафа

#### 3. Вход (5M) — с momentum и fresh crossover
- **Fresh crossover**: EMA9/EMA21 пересечение произошло в последних 3 свечах (не позднее!)
- **Momentum filter**: минимум 2 из последних 3 свечей закрываются в направлении сделки
- **RSI фильтр**: long 25–72, short 32–75
- **Volume фильтр**: объём > 70% от SMA(20)
- Все четыре условия обязательны

#### 4. Уточнение (1M) — гибридный режим
- EMA9/21 выровнены в направлении сделки
- Цена на правильной стороне EMA21
- Включается параметром `use_1m_refinement = True`

### Дополнительные фильтры (в порядке применения)

| Фильтр | Описание |
|--------|----------|
| **Min strength** | Минимальный порог strength: 0.35 в активные часы (12–20 UTC), 0.4 в остальное время |
| **Session filter** | В тихие часы (00–06 UTC) требуется strength ≥ 0.7 |
| **Open Interest** | OI падает >2% → пропуск (unwinding). OI растёт ≥1% → бонус +0.05 к strength |
| **S/R уровни** | Не входить если ближайший S/R < 1 ATR от входа. TP корректируется к S/R |
| **Корреляция** | Не открывать позиции с корреляцией >0.85 в одном направлении |
| **Scalping** | Orderbook imbalance, VWAP deviation, spread |

### Сила сигнала (strength)

Композитный показатель 0.0–1.0, складывается из:
- Volume ratio (текущий объём / средний) × 0.5
- RSI proximity to ideal zone × 0.5
- 15M MACD confirmation бонус +0.1
- 1H bias confirmation бонус +0.1
- RSI-дивергенция бонус +0.2
- OI rising бонус +0.05

---

## Управление рисками

| Параметр | Значение | Описание |
|----------|----------|----------|
| `leverage` | 5x | Кредитное плечо |
| `position_size_pct` | 10% | Риск на сделку от баланса |
| `max_position_usd` | $200 | Жёсткий лимит маржи на одну позицию |
| `max_positions` | 4 | Максимум одновременных позиций |
| `max_exposure_pct` | 40% | Максимум суммарной маржи от баланса |
| `sl_atr_multiplier` | 1.5 | SL = 1.5 × ATR от входа |
| `sl_atr_multiplier_high_vol` | 2.0 | SL = 2.0 × ATR при высокой волатильности (ATR/price > 2%) |
| `sl_min_distance_pct` | 0.5% | Минимальное расстояние SL от цены |
| `tp_rr_ratio` | 1.2 | TP = 1.2 × расстояние SL |

### Расчёт размера позиции

```
risk_amount = balance × 10%
qty = risk_amount / |entry - SL|
margin = qty × entry / leverage
margin = min(margin, balance × 10%, max_position_usd)
```

---

## Управление позициями

### Partial Take Profit
1. **По прибыли в USD**: при profit ≥ $30 → закрытие 50%, SL → breakeven
2. **По RR ratio**: при profit ≥ 1× SL distance → закрытие 50%, SL → breakeven

### Trailing Stop Loss
- После достижения breakeven: SL подтягивается шагами по 0.5× RR
- При profit = 2× RR → SL = entry + 0.5× RR distance
- При profit = 3× RR → SL = entry + 1.0× RR distance

### Stale Profit Close (time-decaying TP)
Чем дольше позиция в плюсе, тем ниже порог для закрытия:

| Время удержания | Порог закрытия |
|-----------------|---------------|
| < 10 мин | Ждём TP / partial TP как обычно |
| 10–15 мин | Закрыть если profit ≥ 30% от TP distance |
| 15–20 мин | Закрыть если profit ≥ 15% от TP distance |
| > 20 мин | Закрыть при любом плюсе (profit > 0) |

### Position Timeout
- Позиция автоматически закрывается через 24 часа

### Flip-механизм (переоценка убыточных позиций)
Если позиция в минусе — бот переоценивает ситуацию:

| Условие | Значение |
|---------|----------|
| Минимальное время удержания | 10 минут |
| Минимальный убыток для переоценки | 0.5% (leveraged) |
| Сила нового сигнала | ≥ 0.5 |
| Максимум флипов на пару | 1 за сессию |
| Кулдаун после флипа | 15 минут |

Логика: если `generate_signal()` даёт **противоположный** сигнал достаточной силы → текущая позиция закрывается → открывается новая в обратном направлении.

### Cooldown после убытка
После закрытия позиции в убыток — пара уходит на cooldown (3 цикла, ~9 минут).

---

## Сканер пар

### Динамический watchlist
1. Загрузка всех USDT linear perpetual тикеров с Bybit
2. Фильтрация: оборот ≥ $10M за 24h
3. Фильтрация: спред ≤ 0.05%
4. Сортировка по обороту (desc)
5. Берутся топ-15 пар

### Скоринг
Для каждой пары из watchlist:
- **Volume ratio** (40%): текущий объём / средний за 20 свечей
- **Momentum** (40%): изменение цены за последние 3 свечи (%)
- **Volatility** (20%): ATR / цена (%)
- Пары с extreme funding rate (>0.1%) исключаются

Топ-5 пар по composite score проходят в стратегию.

### Статический watchlist (fallback)
BTC, ETH, SOL, XRP, DOGE, AVAX, LINK, ADA, MATIC, ARB

---

## Цикл работы

```
Каждые 3 минуты:
  1. Запрос баланса
  2. Синхронизация позиций с биржей
  3. Trailing stops / partial TP
  4. Timeout check
  5. Flip re-evaluation (переоценка убыточных)
  6. Tick cooldowns
  7. Scanner: отбор топ-5 пар
  8. Для каждой пары (если нет позиции, cooldown, лимитов):
     a. generate_signal() — мультитаймфреймовый анализ
     b. Correlation check
     c. Position sizing
     d. Размещение ордера (Market + SL + TP)
  9. Dashboard update
```

---

## Режимы работы

| Режим | API endpoint | Данные | Деньги | Ключи |
|-------|-------------|--------|--------|-------|
| `testnet` | testnet.bybit.com | Тестовые | Виртуальные | Testnet API keys |
| `demo` | api.bybit.com (demo) | **Реальные** | Виртуальные | Основные API keys |
| `live` | api.bybit.com | Реальные | **Реальные** | Основные API keys |

Переключение: параметр `mode` в `config.py` (текущий: `demo`).

---

## Логирование

| Файл | Содержание |
|------|-----------|
| `logs/bot.log` | Полный лог работы (DEBUG+) |
| `logs/trades.log` | Только сделки (OPEN, CLOSED, PARTIAL TP, FLIP, TRAIL) |
| `logs/trades.db` | SQLite журнал: все сделки с метриками для анализа |

### Формат REJECTED
При отклонении сигнала — единый формат:
```
REJECTED SYMBOL | reason: <причина>
```

---

## Индикаторы

| Индикатор | Период | Применение |
|-----------|--------|-----------|
| EMA 9/21 | 15M, 5M, 1M | Trend (15M), entry crossover (5M), refinement (1M) |
| EMA 50/200 | 1H | Background bias filter |
| RSI 14 | 15M, 5M | Overbought/oversold, divergence |
| MACD (12/26/9) | 15M | Trend confirmation bonus |
| ATR 14 | 5M | SL/TP distance, volatility |
| ADX 14 | 15M | Trend strength (flat filter) |
| Volume SMA 20 | 5M | Volume filter |
| VWAP | 5M | Deviation filter (scalping) |

---

## Технологии

- **Python 3.12+**
- **pybit** — официальный SDK Bybit (REST + WebSocket)
- **pandas + pandas-ta** — данные и индикаторы
- **rich** — консольный дашборд
- **SQLite** — журнал сделок
- **python-dotenv** — управление ключами

---

## Конфигурация (.env)

```env
BYBIT_API_KEY=your_api_key
BYBIT_API_SECRET=your_api_secret
```

API ключи **никогда** не хранятся в коде. Файл `.env` в корне проекта.

---

## Запуск

```bash
python -m bybit_bot.main
```

Остановка: Ctrl+C (graceful shutdown).
