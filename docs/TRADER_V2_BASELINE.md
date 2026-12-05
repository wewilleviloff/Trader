# Trader v2 — Agent implementation baseline

This file is a compact working baseline for repository agents. The full feature scope and acceptance criteria are described in the Trader v2 specification supplied by the project owner. If that full specification is later checked into the repository, keep this baseline aligned with it.

## Product scope

- Project: Bybit Automated Trading Bot.
- Target: Bybit USDT Linear Perpetual.
- Runtime: Python 3.12+.
- Account/order environment: Bybit Demo Trading only.
- Market data: public Mainnet market-data streams are allowed; account/private streams and order operations remain Demo.
- Strategy: one Trend Pullback Scalper.
- Preserve the existing React 19, TypeScript, Vite, Tailwind CSS, Zustand Dashboard and SQLite journal.
- Live Trading is explicitly outside scope and must remain blocked.

## Explicitly out of scope

Do not add a historical backtesting engine, paper-trading engine, internal execution simulator, ML signal generation, parallel Standard/Aggressive strategies, automatic leverage growth, or additional strategy filters without a new approved specification.

## Strategy pipeline

All confirmed decisions use closed candles only.

### 15-minute regime

Indicators: EMA 20, EMA 50, ADX 14, DI+ 14, DI− 14, ATR 14.

Long is permitted when close is above EMA20, EMA20 is above EMA50, DI+ is above DI−, and ADX is at least the configurable threshold (initially 18). Short is the mirrored condition. Otherwise NO_TRADE.

### 5-minute setup

A pullback in the permitted 15M direction returns to EMA20 within 0.25 ATR, does not break the nearest structural swing, and a closed candle confirms recovery through EMA20.

Setup states: NONE, LONG_PENDING, LONG_CONFIRMED, SHORT_PENDING, SHORT_CONFIRMED, EXPIRED. Expire after five closed 1M candles without a trigger. Invalidate when the 15M regime changes.

### 1-minute trigger

For Long: active LONG_CONFIRMED, EMA9 above EMA20, a closed 1M candle closes above the previous closed candle high, entry is no farther than 0.75 ATR from EMA20, Execution Cost Model passes, and Risk Engine passes. Short is mirrored.

Use a deterministic signal ID built from symbol, timeframe, candle timestamp, and direction. One signal may create at most one opening attempt.

### Remove legacy strategy filters

The v2 strategy does not use RSI divergence, Bollinger Bands, engulfing/pin-bar detection, Whale Score, Spike Score, 4H/1D trend, 1H exhaustion, CHOP, fixed RSI dead zones, duplicate EMA scoring, or an artificial 92/100 score. RSI may remain for diagnostics only.

## Universe and market data

Initial symbols: BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, DOGEUSDT. Only USDT Linear Perpetual instruments.

Initial scanner values:
- 24h turnover minimum: 20,000,000 USD.
- Maximum bid/ask spread: 0.04%.
- Universe refresh: five minutes.
- Quotes: WebSocket.
- Verify instrument availability, trading status, turnover, spread, and actual execution cost. No pinned-pair bypass around liquidity filters.
- XAUTUSDT and XAGUSDT are excluded from v1 of this strategy. NEARUSDT and HYPEUSDT may be considered later through configuration.

## Execution cost model

Include entry fee, exit fee, spread, expected entry slippage, expected exit slippage, and applicable expected funding. Starting assumptions in the supplied specification are maker 0.0002 and taker 0.00055; these are not guaranteed account fees and must be reconciled with actual Demo executions/account fee data.

Initial constraints:
- Entry: Market.
- TP: Market.
- SL: Market.
- No Stop-Limit and no unprotected fallback entry.
- Minimum reward-to-cost ratio: 2.5.
- Minimum net reward/risk ratio: 1.10.
- Treat Market execution conservatively as taker unless actual fills prove otherwise.

## Risk baseline

Use actual Demo account Equity and Available Balance, not a locally simulated balance.

Initial values:
- Leverage maximum: 3x.
- Risk per trade: 0.50% of Equity.
- Maximum position margin: 10% of Equity.
- Maximum total margin: 30% of Equity.
- Maximum positions: 3.
- Maximum aggregate open risk: 1.50%.
- Daily loss limit: 2.0%.
- Maximum consecutive losses: 3.
- Cooldown after a loss: 180 seconds.

Risk and allocated margin are separate constraints. Compute risk from the stop distance plus round-trip costs. Calculate margin independently. Use Decimal for all monetary, quantity, price, tick-size, and lot-step arithmetic. Round quantity down and reject if below minOrderQty or minNotionalValue. Recheck actual risk after rounding. Validate total portfolio risk and margin before each entry.

Daily loss limit resets by UTC date. When triggered, block new entries but continue managing existing positions and synchronizing with Bybit. Record the reason and expose the blocked state to the Dashboard.

## Stops and position management

Initial SL:
- Structural extreme of the last six closed 5M candles.
- Add a 0.1 ATR buffer.
- Minimum stop distance: 0.7 ATR.
- Maximum stop distance: 1.8 ATR.
- Skip the trade if a valid stop cannot fit this interval. Never widen a stop to rescue a trade.

TP:
- Initial RR target: 1.5.
- Calculate from actual average entry fill and actual SL.
- Reject if a nearby significant level prevents the required minimum net reward/risk.

Breakeven:
- Trigger at +1R.
- Move SL beyond entry by a buffer for fees and expected slippage.
- Confirm the updated protection on the exchange.
- Never move SL in the direction of greater risk.

Trailing:
- May start after +1.5R.
- ATR-based, mirrored for Long/Short, respects tickSize, and only tightens risk.
- Confirm each changed stop on the exchange.

Time stop:
- Maximum holding time: 30 minutes.
- Close Market when the limit expires and the position remains open.
- Do not close solely because a small positive PnL has persisted for several minutes.

Remove legacy Flip, Partial TP, Stale Tier 1/2/3, Near-TP Stall Detector, fixed cash profit targets, and multiple independent close mechanisms. Keep one coherent lifecycle: initial SL/TP, BE, trailing, time stop.

## Execution and recovery requirements

- Generate a unique orderLinkId for every order.
- A Create Order acknowledgement is not proof of a fill.
- Never blindly repeat Create Order after a timeout. Query/reconcile the original order by orderLinkId, order history, executions, and position state.
- Handle partial fills and use actual average fill price and executed quantity.
- Set exchange-side SL/TP after confirmed fills and verify protection through the API.
- If protection cannot be established, emergency-close the filled quantity and verify no position remains.
- Use reduceOnly for closes.
- After Market Close, verify position absence at the exchange.
- When REST is unavailable or market/account data is stale, block new entries.
- Use Private WebSocket for positions/orders/executions/wallet updates and periodically reconcile via REST.
- On restart, restore exchange positions, protections, journal references, and manager state. Exchange positions missing locally must be reconstructed without duplicate journal records.

## Architecture contracts

- Strategy Engine: decisions only; no exchange calls or order placement.
- Risk Engine: validation, sizing, portfolio limits; no signal generation or order placement.
- Order Manager: Bybit operations only; no strategy decisions.
- Position Manager: lifecycle and recovery.
- Trade Journal: SQLite with additive migration; actual exchange fills, fees, funding, and PnL.
- State: one shared source for Engine, API, and Dashboard.
- Health: connection freshness and readiness; unhealthy/stale state blocks new entries.
- FastAPI: authenticated management endpoints, no wildcard CORS, bind to 127.0.0.1 by default.
- React Dashboard: renders backend financial values; it does not calculate authoritative Net PnL or independently mutate positions.

## Module map

The supplied specification calls for substantial v2 changes to config.py, main.py, strategy.py, signal_logic.py, indicators.py, scanner.py, market_data.py, websocket_client.py, risk_manager.py, order_manager.py, position_manager.py, trade_journal.py, dashboard.py, logger.py, and web_server.py. The legacy aggressive.py and events.py are removed from active runtime, not necessarily deleted from history or archive.

Additional allowed modules: models.py, execution_cost.py, state.py, health.py, errors.py.

Preserve SQLite contents. Keep the existing React Dashboard and adapt its components/API contracts rather than rewriting the UI.

## Acceptance

The target is correct behavior on Bybit Demo with real market data: closed-candle strategy, reason-coded signal rejection, correct risk, idempotent execution, exchange-confirmed protection, accurate fills/fees/Net PnL, recovery after restart, authenticated Dashboard controls, healthy reconnects, stale-data entry blocking, and graceful shutdown.

No backtest or paper-trading acceptance stage is required. Unit tests and non-trading integration checks remain required. Demo tests that create or close positions require explicit user authorization.

## Specification questions agents must surface, not guess

Before implementing affected behavior, explicitly resolve:
- Which ATR timeframe is used for 5M pullback distance, 1M overextension, and structural stop bounds.
- Exact definition of EMA20 touch/recovery and “nearest structural swing”.
- The exact significant-level algorithm used to validate net reward/risk.
- Daily-loss baseline (start-of-day Equity, balance, or another approved reference) and whether unrealized PnL is included.
- Exact behavior of Emergency Stop: block new entries only, or also close existing positions.
- Funding horizon and assumptions used for the pre-trade cost estimate.
- Trailing update cadence/step semantics and behavior after exchange rejection.

Do not silently choose values for these ambiguities. Record a decision or ask the owner before implementing them.
