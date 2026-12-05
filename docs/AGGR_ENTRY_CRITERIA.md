# Критерии открытия и блокировки позиций (Aggressive mode)

**После изменений 2026-03-03**

---

## Общие условия (применяются к обоим направлениям)

- **CHOP filter:** при детекции флэта (chop) — блок
- **Anti-chase:** расстояние цены от EMA > `aggr_max_ema_distance_pct` — блок
- **Score spike:** резкий скачок score или смена направления — блок
- **Circuit breaker / cooldown:** пауза после серии SL или cooldown по символу — блок
- **Correlation limit:** превышен лимит позиций в одном направлении (max Buy / max Sell) — блок

---

## BUY (Long)

### Критерии для открытия

1. **1m:** EMA9 > EMA21 (uptrend), RSI в диапазоне `aggr_rsi_long_min`–`aggr_rsi_long_max`
2. **5m или 15m:** хотя бы один TF в uptrend (5m=up ИЛИ 15m=up)
3. **Score:** per-symbol (NEAR 75, XAUT 80, POWER/BTC 70) или 80 aligned / 90 adverse
4. Прохождение всех фильтров (surge, chop и т.д.)

### Блокировка Buy

| Условие | Тип |
|---------|-----|
| 5m ≠ up И 15m ≠ up (оба flat или down) | **Hard block** |
| Цена упала > `aggr_momentum_surge_pct` за последние N свечей | **Hard block** (SURGE) |
| 1m candle range > 1.5× ATR (ATR exhaustion) | **Hard block** |
| CHOP (флэт) | **Hard block** |
| Цена слишком далеко от EMA (chase) | **Hard block** |
| Score < effective_min | **Hard block** |

### Влияние на score (не блокирует)

| 5m | 15m | 1H | Эффект |
|----|-----|-----|--------|
| up | — | — | +15 |
| down | — | — | -15 |
| — | up | — | +20 |
| — | down | — | -20 |
| — | — | up | +15 |
| — | — | down | -20 |

---

## SELL (Short)

### Критерии для открытия

1. **1m:** EMA9 < EMA21 (downtrend), RSI в диапазоне `aggr_rsi_short_min`–`aggr_rsi_short_max`
2. **5m или 15m:** хотя бы один TF в downtrend (5m=down ИЛИ 15m=down)
3. **Score:** per-symbol (NEAR 75, XAUT 80, POWER/BTC 70) или 80 aligned / 90 adverse
4. Прохождение всех фильтров (surge, chop и т.д.)

### Блокировка Sell

| Условие | Тип |
|---------|-----|
| 5m ≠ down И 15m ≠ down (оба flat или up) | **Hard block** |
| Цена выросла > `aggr_momentum_surge_pct` за последние N свечей | **Hard block** (SURGE) |
| 1m candle range > 1.5× ATR (ATR exhaustion) | **Hard block** |
| CHOP (флэт) | **Hard block** |
| Цена слишком далеко от EMA (chase) | **Hard block** |
| Score < effective_min | **Hard block** |

### Влияние на score (не блокирует)

| 5m | 15m | 1H | Эффект |
|----|-----|-----|--------|
| down | — | — | +15 |
| up | — | — | -15 |
| — | down | — | +20 |
| — | up | — | -20 |
| — | — | down | +15 |
| — | — | up | -20 |

---

## Per-symbol min score

| Символ | Min score |
|--------|-----------|
| NEARUSDT | 75 |
| XAUTUSDT | 80 |
| POWERUSDT | 70 |
| BTCUSDT | 70 |
| Остальные | 80 aligned / 90 adverse |

---

## 1H hard block (NEAR)

Для **NEARUSDT** (и других из `aggr_1h_block_symbols`): вход **запрещён**, если 1H против направления.

- **Buy** при 1H=down → блок
- **Sell** при 1H=up → блок

Для остальных пар 1H только влияет на score (+15 / -20).

---

## ATR exhaustion filter

Фильтр блокирует вход, если цена уже совершила резкое движение (пик).

- Проверяет последние `aggr_atr_exhaustion_lookback` (3) свечей 1m
- Если range свечи (high - low) > `aggr_atr_exhaustion_mult` (1.5) × ATR → **hard block**
- Предотвращает вход на пиках/дне, когда SL гарантированно будет выбит
- Индикатор на дашборде: красная мигающая точка «ATR ex.»

| Параметр | Значение | Описание |
|----------|----------|----------|
| `aggr_atr_exhaustion_enabled` | `True` | Вкл/выкл фильтра |
| `aggr_atr_exhaustion_mult` | `1.5` | Множитель ATR для порога |
| `aggr_atr_exhaustion_lookback` | `3` | Кол-во последних 1m свечей для проверки |

---

## Итог по flat

**Flat** (нет чёткого тренда по EMA) = **нет подтверждения**.

- **Buy:** нужен 5m=up ИЛИ 15m=up. Если оба flat → блок.
- **Sell:** нужен 5m=down ИЛИ 15m=down. Если оба flat → блок.

Примеры:
- 5m flat, 15m up → Buy разрешён, Sell заблокирован
- 5m flat, 15m flat → Buy и Sell заблокированы
- 5m up, 15m up → Buy разрешён (при достаточном score), Sell заблокирован
