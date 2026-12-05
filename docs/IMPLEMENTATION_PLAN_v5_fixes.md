# План внедрения рекомендаций — AI PROX Aggressive Scalping v5

На основе анализа стратегии. Все изменения привязаны к конкретным файлам и строкам.

---

## Фаза 1: Критические математические исправления

### 1. RR — исправить отрицательное соотношение (приоритет: критический)

**Проблема:** RR = 1.7/2.6 = 0.654. Для 70% WR нужен минимум ~62–63%, маржа мала.

**Файл:** `bybit_bot/config.py`

| Параметр | Текущее | Новое | Комментарий |
|----------|---------|-------|-------------|
| `aggr_tp_atr_mult` | 1.7 | **2.0** или **2.2** | RR = 2.0/2.6 ≈ 0.77 или 2.2/2.6 ≈ 0.85 |
| `aggr_sl_atr_mult` | 2.6 | 2.6 (оставить) | или альтернатива: SL=1.8, TP=2.0 → RR=1.11 |

**Рекомендация:** TP = 2.0× ATR (консервативно) или 2.2× ATR (агрессивнее).

---

### 2. Цель доходности — пересмотр ожиданий (приоритет: критический)

**Проблема:** 3–10%/день нереалистично при текущих параметрах.

**Действия:**
- Добавить в `config.py` или README комментарий с реалистичной целью: **0.5–2% в сутки**.
- Опционально: параметр `aggr_target_daily_pct: float = 1.5` для логирования/мониторинга (не влияет на логику).

**Файл:** `bybit_bot/config.py` — добавить после `aggr_base_balance`:
```python
aggr_target_daily_pct: float = 1.5  # realistic target 0.5–2%/day
```

---

### 3. HTF блоки → штрафной скоринг (приоритет: критический)

**Проблема:** 4H и 1D жёстко блокируют сделки в трендовых рынках (40–60% потерь).

**Файл:** `bybit_bot/aggressive.py` (строки 811–824)

**Текущая логика:**
```python
# 4H block: Sell if 4H up, Buy if 4H down
if cfg.aggr_4h_trend_enabled:
    trend_4h = _get_4h_trend(symbol)
    if trend_4h:
        if (direction == "short" and trend_4h == "up") or (direction == "long" and trend_4h == "down"):
            return None  # HARD BLOCK

# 1D block: аналогично
```

**Новая логика:**
- Убрать `return None` для 4H и 1D.
- Добавить штрафы к score:
  - 4H против сигнала: **−25**
  - 1D против сигнала: **−30**
- Порог `aggr_min_score_adverse` (99) уже учитывает adverse — калибровать при необходимости.

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_4h_against_penalty: int = 25
aggr_1d_against_penalty: int = 30
```

**Файл:** `bybit_bot/aggressive.py` — заменить блоки на штрафы (после строки 808, перед impulse):
```python
# 4H penalty (no block)
if cfg.aggr_4h_trend_enabled:
    trend_4h = _get_4h_trend(symbol)
    if trend_4h:
        if (direction == "short" and trend_4h == "up") or (direction == "long" and trend_4h == "down"):
            score -= getattr(cfg, "aggr_4h_against_penalty", 25)
            score_parts.append("4H-25")

# 1D penalty (no block)
if cfg.aggr_1d_trend_enabled:
    trend_1d = _get_1d_trend(symbol)
    if trend_1d:
        if (direction == "short" and trend_1d == "up") or (direction == "long" and trend_1d == "down"):
            score -= getattr(cfg, "aggr_1d_against_penalty", 30)
            score_parts.append("1D-30")
```

**Важно:** Штрафы применяются ДО проверки `score < effective_min`. Переместить блоки 4H/1D выше по коду — в секцию скоринга (после 1H score, ~строка 852), а не как ранний return.

---

### 4. RSI Dead Zone — расширить диапазоны (приоритет: важный)

**Проблема:** Buy только при RSI 35–45 или 65+; Sell при <45 или 56–75. Слишком узко.

**Файл:** `bybit_bot/config.py` (строки 217–225)

| Параметр | Текущее | Новое |
|----------|---------|-------|
| `aggr_rsi_long_min` | 35 | **40** |
| `aggr_rsi_long_max` | 65 | **72** |
| `aggr_rsi_long_block_low` | 45 | — (убрать dead zone) |
| `aggr_rsi_long_block_high` | 65 | — |
| `aggr_rsi_short_min` | 30 | **28** |
| `aggr_rsi_short_max` | 75 | **75** |
| `aggr_rsi_short_block_low` | 45 | — |
| `aggr_rsi_short_block_high` | 56 | — |

**Новая логика:** Убрать dead zone как блок. Разрешить:
- **Buy:** RSI 40–72 (без блока 45–65)
- **Sell:** RSI 28–60

**Опционально:** RSI в бывшей dead zone (45–65 для Buy, 45–56 для Sell) → штраф −10 к score вместо блока.

**Файл:** `bybit_bot/aggressive.py` (строки 524–536) — упростить RSI gate:
```python
# Buy: RSI 40–72
if ema_aligned_long:
    if cfg.aggr_rsi_long_min <= rsi <= cfg.aggr_rsi_long_max:
        direction = "long"
        if cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high:
            score -= 10  # dead zone penalty (optional)
# Sell: RSI 28–60
if direction is None and ema_aligned_short:
    if cfg.aggr_rsi_short_min <= rsi <= cfg.aggr_rsi_short_max:
        direction = "short"
        if cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high:
            score -= 10
```

Или проще: убрать блок полностью, оставить только min/max.

---

### 5. Whale block vs boost — разделить диапазоны (приоритет: важный)

**Проблема:** 2.5–3× и ≥3× неразличимы, одна ситуация то boost, то block.

**Файл:** `bybit_bot/config.py` (строки 308–312)

| Параметр | Текущее | Новое |
|----------|---------|-------|
| `aggr_whale_vol_block_mult` | 3.0 | **4.0** |
| `aggr_whale_vol_boost_mult` | 2.5 | **1.5** |
| — | — | `aggr_whale_vol_neutral_high: float = 2.5` |
| — | — | `aggr_whale_vol_neutral_low: float = 2.5` |

**Новая логика в `aggressive.py` (строки 727–741):**
```python
# Volume 1.5–2.5× → boost +15
# Volume 2.5–4× → нейтрально
# Volume >4× → блок
if cfg.aggr_whale_enabled and vol_ratio > 0:
    if vol_ratio >= cfg.aggr_whale_vol_block_mult:  # >4
        _whale_state_cache[symbol] = ("block", time.time())
        log.info("AGGR %s: WHALE BLOCK — vol_ratio %.1fx >= %.1fx", ...)
        return None
    elif vol_ratio >= cfg.aggr_whale_vol_boost_mult and vol_ratio < getattr(cfg, "aggr_whale_vol_neutral_high", 2.5):
        _whale_state_cache[symbol] = ("boost", time.time())
        score += cfg.aggr_whale_vol_boost_score
        score_parts.append("WHALE+15")
    # 2.5–4×: neutral, no block, no boost
    else:
        _whale_state_cache[symbol] = (None, time.time())
```

**Опционально:** Проверка за последние 3 свечи (усреднённый vol_ratio) — требует доработки расчёта vol_ratio.

---

## Фаза 2: Серьёзные несостыковки

### 6. Session фильтры per-symbol (приоритет: важный)

**Проблема:** Один hard block 01:45–07:00 и kill zones для всех пар. XAU/XAG/BTC имеют разные активные сессии.

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_session_per_symbol: dict[str, dict] = field(default_factory=lambda: {
    "XAUTUSDT": {"hard_block": [(2, 0), (6, 0)], "kill": []},
    "XAGUSDT":  {"hard_block": [(2, 0), (6, 0)], "kill": []},
    "BTCUSDT":  {"hard_block": [(2, 0), (7, 0)], "kill": [(7, 8)]},
    "ETHUSDT":  {"hard_block": [(2, 0), (7, 0)], "kill": [(7, 8)]},
    "NEARUSDT": {"hard_block": [(1, 45), (7, 0)], "kill": [(7, 8), (13, 15)]},
    "HYPEUSDT": {"hard_block": [(1, 45), (7, 0)], "kill": [(7, 8), (13, 15)]},
})
# Если символ не в словаре — использовать глобальные aggr_session_block_windows, aggr_session_kill_zones
```

**Файл:** `bybit_bot/aggressive.py` (строки 745–780) — заменить логику:
- Для каждого symbol проверять `aggr_session_per_symbol.get(symbol)`.
- Если есть — использовать per-symbol `hard_block` и `kill`.
- Иначе — текущие глобальные настройки.

---

### 7. BE логика — исправить условия (приоритет: важный)

**Проблема:** "5 минут в плюсе" без минимального профита → BE при 0.05% и сразу выбивается. BE buffer 0.15% съедает 17–37% TP.

**Файл:** `bybit_bot/config.py` (строки 214–216)

| Параметр | Текущее | Новое |
|----------|---------|-------|
| `aggr_trail_be_atr_mult` | 0.5 | 0.5 (оставить) |
| `aggr_trail_be_minutes` | 5 | **убрать как самостоятельный триггер** |
| `aggr_be_min_profit_pct` | 0.15 | **0.08** |

**Файл:** `bybit_bot/aggressive.py` (строки 1171–1175):
```python
# Было:
should_be = pnl_pct >= be_threshold_pct or (held_minutes >= cfg.aggr_trail_be_minutes and pnl_pct > fee_pct)

# Стало: только ATR условие + минимальный профит
min_profit_for_be = max(0.25, be_threshold_pct)  # min 0.25% или 0.5×ATR
should_be = pnl_pct >= min_profit_for_be
```

И изменить buffer:
```python
min_profit_pct = getattr(cfg, "aggr_be_min_profit_pct", 0.08) / 100  # было 0.15
```

---

### 8. T3 vs trailing — условное применение (приоритет: важный)

**Проблема:** T3 (25 мин) принудительно закрывает при любой прибыли, даже если trailing активен и позиция движется хорошо.

**Файл:** `bybit_bot/aggressive.py` (строки 1076–1080)

**Новая логика:**
```python
# T3 применять только если trailing НЕ продвинулся за последние 10 минут
elif held_minutes >= cfg.aggr_stale_tier3_minutes:
    # Проверка: trailing прогрессировал?
    trailing_progressed = pos.trail_level > 1  # BE=1, steps 2+
    if not trailing_progressed:
        close_reason = "STALE_T3"
    else:
        # Trailing активен — не закрывать по T3, дать trailing работать
        pass  # skip T3
```

**Уточнение:** Нужно хранить `last_trail_update_time` в `AggrPosition` или проверять `trail_level > 1`. Если trail_level > 1 — trailing сработал, не применять T3.

---

### 9. EMA distance — чёткая градация pullback (приоритет: средний)

**Проблема:** Блок >0.65%, бонус "у EMA" — неопределённая зона 0.3–0.65%.

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_ema_distance_strong_pullback_pct: float = 0.2   # 0–0.2% → +15
aggr_ema_distance_pullback_pct: float = 0.4          # 0.2–0.4% → +10
aggr_ema_distance_neutral_high_pct: float = 0.65     # 0.4–0.65% → 0
# >0.65% → блок (aggr_max_ema_distance_pct)
```

**Файл:** `bybit_bot/aggressive.py`:
- Блок: `ema_dist_pct > cfg.aggr_max_ema_distance_pct` (оставить)
- Pullback scoring (вместо единого +10):
  - 0–0.2%: +15
  - 0.2–0.4%: +10
  - 0.4–0.65%: 0
  - >0.65%: блок (уже есть)

---

### 10. Max positions — симметрия (приоритет: средний)

**Файл:** `bybit_bot/config.py` (строки 291–292)

| Параметр | Текущее | Новое |
|----------|---------|-------|
| `aggr_max_same_direction_buy` | 3 | **2** |
| `aggr_max_same_direction_sell` | 2 | **2** |
| `aggr_max_positions` | 5 | **3** (max total) |

**Логика:** Max Total = 3 (не более 3 одновременно). Уже проверяется `len(positions) >= cfg.aggr_max_positions` и `same_dir >= limit`.

---

## Фаза 3: Новые фильтры и защита

### 11. Correlation filter — XAU/XAG mutex (приоритет: критический)

**Проблема:** XAU и XAG коррелируют. Mutex есть для BTC/ETH — расширить на XAU/XAG.

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_xau_xag_mutex: list[str] = field(default_factory=lambda: ["XAUTUSDT", "XAGUSDT"])
```

**Файл:** `bybit_bot/aggressive.py` (после BTC/ETH mutex, ~строка 1552):
```python
# XAU/XAG mutex: only one of them open at a time
if symbol in getattr(cfg, "aggr_xau_xag_mutex", ["XAUTUSDT", "XAGUSDT"]):
    other_in_pos = any(
        s in positions for s in cfg.aggr_xau_xag_mutex if s != symbol
    )
    if other_in_pos:
        log.debug("AGGR %s: mutex — XAU/XAG already has open position", symbol)
        continue
```

---

### 12. Drawdown circuit breaker (приоритет: критический)

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_daily_drawdown_limit_pct: float = 3.0   # stop trading for the day
aggr_session_loss_limit_pct: float = 2.0      # stop for session (e.g. 4h window)
aggr_consecutive_losses_pause: int = 3       # pause 30 min after 3 losses
aggr_consecutive_losses_pause_sec: int = 1800  # 30 min
```

**Файл:** `bybit_bot/aggressive.py`:
- Отслеживать `daily_pnl` (с начала UTC дня) и `session_pnl` (скользящее окно).
- При `daily_pnl < -aggr_daily_drawdown_limit_pct * balance / 100` → стоп на день.
- При `session_pnl < -aggr_session_loss_limit_pct * balance / 100` → пауза до конца сессии.
- `consecutive_losses` уже есть (`aggr_max_consecutive_losses`, `aggr_consecutive_loss_pause_sec`) — проверить значения (3 и 1800).

**Текущие параметры:** `aggr_max_consecutive_losses: 4`, `aggr_consecutive_loss_pause_sec: 300`. Рекомендация: 3 и 1800.

---

### 13. Spread/liquidity check (приоритет: важный)

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_max_spread_pct: dict[str, float] = field(default_factory=lambda: {
    "BTCUSDT": 0.03,
    "ETHUSDT": 0.04,
    "XAUTUSDT": 0.05,
    "NEARUSDT": 0.08,
    "XAGUSDT": 0.10,
    "HYPEUSDT": 0.12,
})
```

**Файл:** `bybit_bot/aggressive.py` — в начале `_aggressive_signal` (после получения данных) или перед открытием:
```python
from bybit_bot.market_data import get_spread_pct
spread = get_spread_pct(symbol)
max_spread = cfg.aggr_max_spread_pct.get(symbol, 0.08)
if spread is not None and spread > max_spread:
    log.debug("AGGR %s: spread %.3f%% > %.3f%%, skip", symbol, spread, max_spread)
    return None
```

---

### 14. News/event filter (приоритет: важный)

**Сложность:** Требует внешний источник (investing.com API или файл).

**Минимальная реализация:**
- Файл `bybit_bot/data/economic_events.json` или `.yaml` с датами/временем событий.
- Формат: `{ "datetime_utc": "2025-03-17T14:30", "type": "FOMC", "block_symbols": ["XAUTUSDT", "XAGUSDT", "BTCUSDT"] }`
- За 15 мин до и 30 мин после → блок для указанных символов.

**Файл:** `bybit_bot/events.py` (новый):
```python
def is_event_blocking(symbol: str, utc_now: datetime) -> bool:
    # Load events from file, check if symbol in block list for window
    ...
```

**Файл:** `bybit_bot/aggressive.py` — вызов перед открытием:
```python
if _is_event_blocking(symbol):
    log.debug("AGGR %s: economic event block", symbol)
    continue
```

**Приоритет:** Средний (можно отложить, реализовать позже).

---

### 15. Slippage / Stop-Limit для SL (приоритет: важный)

**Проблема:** Stop-market на быстром движении даёт slippage 0.05–0.2%. Для малоликвидных пар — Stop-Limit с буфером.

**Файл:** `bybit_bot/config.py` — добавить:
```python
aggr_sl_order_type_per_symbol: dict[str, str] = field(default_factory=lambda: {
    "BTCUSDT": "STOP_MARKET",
    "ETHUSDT": "STOP_MARKET",
    "NEARUSDT": "STOP_LIMIT",
    "XAGUSDT": "STOP_LIMIT",
    "HYPEUSDT": "STOP_LIMIT",
    "XAUTUSDT": "STOP_MARKET",
})
aggr_sl_limit_buffer_pct: float = 0.1  # for STOP_LIMIT: limit = sl ± 0.1%
```

**Файл:** `bybit_bot/order_manager.py`:
- Bybit API: при `place_order` с `stopLoss` — тип SL задаётся через `slTriggerBy` и `slOrderType`.
- Для STOP_LIMIT: `slOrderType="Limit"`, `slLimitPrice` = sl + buffer (Sell) или sl - buffer (Buy).

**Примечание:** Bybit V5 API для linear perpetual — проверить поддержку `slOrderType` в pybit.

---

## Порядок внедрения

| Фаза | Задачи | Длительность |
|------|--------|--------------|
| **1** | 1–5 (RR, цель, HTF, RSI, Whale) | 1–2 дня |
| **2** | 6–10 (Session, BE, T3, EMA, Max pos) | 1–2 дня |
| **3** | 11–13 (Correlation, Drawdown, Spread) | 1 день |
| **4** | 14–15 (News, Slippage) | 1–2 дня (опционально) |

---

## Чек-лист перед деплоем

- [ ] Все изменения в `config.py` задокументированы
- [ ] Тесты на demo/testnet: RR, BE, trailing, T3
- [ ] Проверка session per-symbol для XAU, BTC
- [ ] Drawdown breaker не срабатывает при нормальной работе
- [ ] Spread check не блокирует ликвидные пары в норме

---

## Сводная таблица файлов

| Файл | Изменения |
|------|-----------|
| `config.py` | Параметры 1–5, 6, 7, 9, 10, 11, 12, 13, 15 |
| `aggressive.py` | Логика 3–9, 11, 12, 13, 14 (в т.ч. HTF scoring, RSI, whale, session, BE, T3, EMA, mutex) |
| `order_manager.py` | SL order type (15) |
| `events.py` | Новый модуль (14) |
