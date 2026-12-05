# План изменений веб-дашборда после внедрения фаз 1–3

Анализ последних изменений стратегии и необходимых правок в dashboard и backend для корректного отображения.

---

## 1. Backend: pairs_monitor — RSI блоки (обязательно)

**Проблема:** Логика `rsi_blocked_buy` и `rsi_blocked_sell` в `aggressive.py` (строки 1814–1821) не соответствует новой конфигурации RSI.

**Было (старая логика):**
- Buy: блок при RSI ≥ 65 или в dead zone 45–65
- Sell: блок при RSI в dead zone 45–56

**Стало (новая логика):**
- Buy: разрешено 40–72, блок при RSI < 40 или RSI > 72
- Sell: разрешено 28–60, блок при RSI < 28 или RSI > 60

**Файл:** `bybit_bot/aggressive.py` (строки 1814–1821)

```python
# Было:
rsi_blocked_buy = (
    rsi_val >= cfg.aggr_rsi_long_max
    or (cfg.aggr_rsi_long_block_low <= rsi_val < cfg.aggr_rsi_long_block_high)
)
rsi_blocked_sell = (
    cfg.aggr_rsi_short_block_low <= rsi_val < cfg.aggr_rsi_short_block_high
)

# Стало:
rsi_blocked_buy = (
    rsi_val < cfg.aggr_rsi_long_min or rsi_val > cfg.aggr_rsi_long_max
)
rsi_blocked_sell = (
    rsi_val < cfg.aggr_rsi_short_min or rsi_val > cfg.aggr_rsi_short_max
)
```

**Влияние:** Pairs Monitor — индикатор RSI (RsiBlockDot) будет корректно показывать блок Buy/Sell.

---

## 2. Dashboard: PositionsTable — leverage в PnlDonut (обязательно)

**Проблема:** В `PositionsTable.tsx` (строка 72) `leverage` захардкожен как 3, тогда как в конфиге `aggr_leverage = 5`.

**Файл:** `dashboard/src/components/PositionsTable.tsx`

```tsx
// Было:
const leverage = 3;

// Стало: использовать из store
const leverage = useDashboard((s) => s.leverage) || 5;
```

**Влияние:** Donut прогресса PnL к TP/SL будет считаться с правильным плечом.

---

## 3. Dashboard: SettingsPanel — Max Buy/Sell (рекомендуется)

**Проблема:** Max Buy/Sell имеют `max={4}`, при этом `aggr_max_positions = 3` и `aggr_max_same_direction_buy/sell = 2`.

**Файл:** `dashboard/src/components/SettingsPanel.tsx`

- Max Buy: `max={4}` → `max={3}` (логически maxTotal=3)
- Max Sell: `max={4}` → `max={3}`

**Опционально:** Добавить поле «Max Total» и отображение `maxPositions` из hub (сейчас приходит, но не показывается).

---

## 4. Dashboard: Pairs Monitor — WhaleDot «neutral» (опционально)

**Текущее состояние:** Whale: block=синий, boost=жёлтый, иначе=серый. При новой логике 2.5–4× = neutral (серый).

**Рекомендация:** Оставить как есть. Серый = neutral/нет сигнала. При желании можно добавить tooltip: «Whale: block / boost / neutral».

---

## 5. Dashboard: 4H/1D — adverse (опционально)

**Текущее состояние:** 4H и 1D показывают только тренд (up/down/flat). Теперь они дают штраф, а не блок.

**Рекомендация:** Текущее отображение тренда достаточно. При желании можно добавить индикатор «4H-» / «1D-», когда тренд против сигнала (требует `4hAgainst` / `1dAgainst` в pairs_monitor).

---

## 6. Dashboard: Drawdown circuit breaker (опционально)

**Текущее состояние:** Drawdown breaker срабатывает в backend, но в UI не отображается.

**Рекомендация:** Добавить в hub и snapshot:
- `drawdownDailyActive: bool`
- `drawdownSessionActive: bool`

И показывать баннер в Header при активном breaker: «Drawdown: daily -3%» или «Session -2%».

---

## 7. Dashboard: Open Positions — trail_level (опционально)

**Текущее состояние:** T3 не закрывает при активном trailing (`trail_level > 1`). В UI нет информации о trail_level.

**Рекомендация:** Добавить в `rt_pos` поле `trailLevel` и отображать в PositionsTable (например, «BE» или «Trail 2») для понимания, что trailing активен.

---

## Сводная таблица

| # | Изменение | Файл | Приоритет |
|---|-----------|------|-----------|
| 1 | RSI blocked logic | `aggressive.py` | Обязательно |
| 2 | Leverage в PnlDonut | `PositionsTable.tsx` | Обязательно |
| 3 | Max Buy/Sell constraints | `SettingsPanel.tsx` | Рекомендуется |
| 4 | Whale tooltip | `PairsMonitor.tsx` | Опционально |
| 5 | 4H/1D adverse indicator | `aggressive.py` + `PairsMonitor.tsx` | Опционально |
| 6 | Drawdown banner | `web_server.py` + `aggressive.py` + `Header.tsx` | Опционально |
| 7 | Trail level в позициях | `aggressive.py` + `PositionsTable.tsx` | Опционально |

---

## Минимальный набор (обязательно)

1. **aggressive.py** — исправить `rsi_blocked_buy` и `rsi_blocked_sell`
2. **PositionsTable.tsx** — использовать `leverage` из store в PnlDonut

Остальное — по желанию.
