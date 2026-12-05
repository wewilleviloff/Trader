---
name: trend-pullback-strategy
description: Implement or review Trader v2's pure Trend Pullback Scalper logic across 15M regime, 5M pullback setup, and 1M entry trigger, including closed-candle rules, setup states, expiry, invalidation, and signal deduplication.
argument-hint: "[strategy function, timeframe, state transition, or signal defect]"
---

# Trend Pullback Scalper

## Mission

Implement only the strategy defined by docs/TRADER_V2_BASELINE.md. Keep decision logic deterministic, pure, independently testable, and free of exchange/network side effects.

## Architecture boundary

- Strategy and signal_logic own decision rules only.
- No REST/WebSocket calls, order placement, account reads, Risk Engine side effects, SQLite writes, or global mutable trading state.
- Inputs are normalized, ordered candle/indicator data and configuration. Outputs are typed decision objects with explicit rejection reasons.
- Risk Engine and Order Manager are downstream consumers; they do not change the strategy result.

## Timeframe sequence

### 15M regime

Use EMA20, EMA50, ADX14, DI+14, DI−14, and ATR14. Long requires close > EMA20 > EMA50, DI+ > DI−, and ADX >= configurable threshold (initially 18). Short is mirrored. Otherwise return NO_TRADE.

### 5M setup

The setup must agree with the current 15M regime. Price pulls back to EMA20 within 0.25 ATR, the pullback does not violate the nearest structural swing, and a closed candle confirms recovery above EMA20 for Long (below for Short).

Maintain explicit states: NONE, LONG_PENDING, LONG_CONFIRMED, SHORT_PENDING, SHORT_CONFIRMED, EXPIRED. Expire after five closed 1M candles without a trigger. Invalidate immediately if the 15M regime changes or the setup conditions cease to hold.

### 1M trigger

For Long require an active LONG_CONFIRMED setup, EMA9 > EMA20, a closed candle close above the previous closed candle high, entry no farther than 0.75 ATR from EMA20, and successful downstream Execution Cost and Risk checks. Short is mirrored.

A forming candle is never sufficient for regime confirmation, setup confirmation, trigger, stop swing, or signal timestamp.

## Determinism and data correctness

- Sort candles by exchange timestamp ascending; reject duplicate or non-monotonic timestamps unless the caller explicitly normalizes them.
- Check warm-up length and finite numeric values before using indicators.
- Define one convention for timestamp units and candle closure. Do not mix local wall-clock time with exchange candle timestamps.
- Avoid look-ahead: use only values knowable at the decision timestamp.
- Signal ID must encode symbol, timeframe, candle timestamp, and direction. Persist or otherwise deduplicate attempted entries so repeated evaluation cannot open twice.
- Each rejection must have a stable machine-readable reason code and a useful diagnostic message.

## Allowed indicators and prohibited additions

Keep EMA, ATR, ADX, DI+, DI−. RSI is permitted for display/diagnostics only. Do not use RSI as a gate. Do not restore legacy MACD, Bollinger, divergence, candlestick pattern, Whale/Spike scores, CHOP, 4H/1D trend, 1H exhaustion, duplicate EMA scoring, fixed RSI zones, or artificial weighted confidence.

Do not invent extra thresholds, cooldowns, confidence cutoffs, or filters not in the baseline.

## Stop and target inputs

The initial stop is based on the structural extreme of the last six closed 5M candles, with a 0.1 ATR buffer and an allowed distance range of 0.7–1.8 ATR. Initial target is 1.5R from actual fill and actual stop. The ATR timeframe for specific distance checks and the exact swing/level algorithms are unresolved in the baseline; surface these decisions instead of guessing.

## Required tests

Test Long/Short symmetry, regime boundaries, ADX threshold, EMA ordering, pullback distance boundaries, structural invalidation, setup state transitions, exact expiry after five closed 1M candles, regime-change invalidation, trigger candle closure, previous-candle high/low, overextension boundary, signal ID stability, and duplicate-signal rejection. Tests must use deterministic fixtures and no Bybit calls.
