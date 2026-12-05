# План: вход и TP/SL лимитными ордерами

**Цель:** максимум сделок + минимизация комиссий без изменения стратегии.

**Комиссии Bybit (USDT Perpetual):**
- Maker: 0.02%
- Taker: 0.055%

**Текущее состояние:**
- **Entry:** Market (taker 0.055%)
- **TP:** Limit (maker 0.02%) — уже включено через `aggr_tp_limit_order=True`
- **SL:** при срабатывании → Market (taker 0.055%)

---

## 1. Вход (Entry) лимитом

### Проблема
Лимит по цене ниже рынка (Buy) или выше (Sell) даёт maker, но:
- цена может уйти и ордер не исполнится;
- частичное исполнение;
- проскальзывание при быстром движении.

### Варианты

#### A. Limit + PostOnly (строгий maker)
- `orderType=Limit`, `timeInForce=PostOnly`
- Цена: bid (Buy) или ask (Sell) — добавляем ликвидность
- **Плюс:** гарантированно maker
- **Минус:** если цена уже прошла — ордер отменяется, сделки нет

#### B. Limit + GTC с таймаутом (рекомендуется)
- `orderType=Limit`, `timeInForce=GTC`
- Цена: bid + 1 tick (Buy) или ask - 1 tick (Sell) — чуть агрессивнее для повышения fill rate
- Таймаут: 5–15 сек
- Если не исполнен → отмена и fallback на Market
- **Плюс:** часть сделок по maker, остальные — по market
- **Минус:** задержка входа на 5–15 сек

#### C. Леджер (несколько ордеров)
- 2–3 лимитных ордера на разных уровнях (bid, bid-1tick, bid-2ticks для Buy)
- Первый исполненный → отмена остальных
- **Плюс:** выше шанс войти по maker
- **Минус:** сложнее логика, лимит 10 conditional orders per symbol

#### D. Динамическое обновление
- Раз в 1–2 сек обновлять цену лимитного ордера (cancel + replace)
- Следовать за bid/ask
- **Плюс:** ордер всегда «на уровне» рынка
- **Минус:** много API-вызовов, риск rate limit, возможны гэпы

### Рекомендация по Entry
**Вариант B** — Limit GTC с таймаутом 5–10 сек и fallback на Market. Баланс между fill rate и экономией комиссий.

---

## 2. TP лимитом

**Уже реализовано.** `aggr_tp_limit_order=True` → TP как Limit (maker 0.02%).

Риск: цена может пройти TP и не исполнить лимит. Для скальпинга TP обычно близко — риск умеренный. Можно оставить как есть.

---

## 3. SL лимитом

### Проблема
При срабатывании SL цена часто быстро уходит. Limit SL:
- **Плюс:** maker при исполнении
- **Минус:** при гэпе вниз (Long) или вверх (Short) ордер может не исполниться → позиция остаётся открытой, убыток растёт

### Варианты

#### A. Limit SL (Bybit: `slOrderType=Limit`, `slLimitPrice`)
- `tpslMode=Partial` обязателен
- `slLimitPrice` = trigger price (или чуть лучше для нас)
- **Риск:** при резком движении — неисполнение, «зависшая» позиция

#### B. Limit SL + резервный Market
- При триггере SL: ставим Limit SL
- Параллельно: conditional order или мониторинг — если цена ушла на X% за trigger за T сек → Market close
- **Плюс:** защита от «зависания»
- **Минус:** сложная логика, два механизма закрытия

#### C. SL остаётся Market (консервативно)
- SL — критичен для риска
- Экономия 0.035% на SL vs риск незакрытой позиции
- На $200 позиции: ~$0.07 экономии на сделку
- **Рекомендация:** для скальпинга с коротким SL оставить SL как Market

### Рекомендация по SL
**Оставить SL как Market** — надёжность важнее небольшой экономии. Limit SL имеет смысл только при очень ликвидных парах и спокойном рынке.

---

## 4. Сводка по комиссиям

| Сценарий | Entry | TP | SL | Round-trip fee |
|----------|-------|----|----|----------------|
| Текущий (TP limit) | Taker 0.055% | Maker 0.02% | Taker 0.055% | 0.075% |
| Entry limit + TP limit | Maker 0.02% | Maker 0.02% | Taker 0.055% | 0.075% |
| Всё limit | Maker 0.02% | Maker 0.02% | Maker 0.02% | 0.06% |

**Экономия при Entry limit:** 0.035% на вход ≈ $0.07 на $200 позиции.  
**Экономия при SL limit:** ещё 0.035% на выход, но с риском незакрытия.

---

## 5. План внедрения (поэтапно)

### Фаза 1: Entry limit с таймаутом (низкий риск)
1. Добавить `aggr_entry_limit_order: bool = False` в config
2. При сигнале: получать bid/ask (orderbook или ticker)
3. Ставить Limit GTC: Buy @ bid+1tick, Sell @ ask-1tick
4. Таймер 5–10 сек: если не filled → cancel, fallback Market
5. Метрики: % сделок по maker entry, % fallback

### Фаза 2: Опциональный Limit SL (эксперимент)
1. Добавить `aggr_sl_limit_order: bool = False`
2. При `tpslMode=Partial`: `slOrderType=Limit`, `slLimitPrice=stopLoss`
3. Мониторинг: если SL triggered но позиция не закрыта через 3–5 сек → Market close
4. Сравнить fill rate и PnL с чисто Market SL

### Фаза 3: Леджер (опционально)
- Если Фаза 1 даёт низкий fill rate — попробовать 2 ордера (bid и bid-1tick)

---

## 6. Технические детали

### Получение bid/ask
- REST: `GET /v5/market/tickers?symbol=BTCUSDT` → `bid1Price`, `ask1Price`
- Или WebSocket `tickers` — уже может быть в `market_data`

### Параметры Limit Entry (Bybit V5)
```python
session.place_order(
    category="linear",
    symbol=symbol,
    side=side,
    orderType="Limit",
    qty=str(qty),
    price=str(limit_price),  # bid+1tick (Buy) или ask-1tick (Sell)
    timeInForce="GTC",
    # SL/TP — как сейчас, отдельно или inline
)
```

### Limit SL (tpslMode=Partial)
```python
tp_kwargs = {
    "tpslMode": "Partial",
    "tpOrderType": "Limit",
    "tpLimitPrice": str(tp_price),
}
if cfg.aggr_sl_limit_order:
    tp_kwargs["slOrderType"] = "Limit"
    tp_kwargs["slLimitPrice"] = str(sl_price)
```

---

## 7. Итог

| Действие | Рекомендация | Риск |
|----------|--------------|------|
| Entry limit | Да, с таймаутом и fallback | Низкий |
| TP limit | Уже есть | — |
| SL limit | Нет (или только как эксперимент) | Высокий |

**Приоритет:** Entry limit (Фаза 1) даёт основную экономию при минимальном риске пропуска сделок.
