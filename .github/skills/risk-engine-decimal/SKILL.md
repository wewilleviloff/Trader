---
name: risk-engine-decimal
description: Build or review Trader v2 position sizing and portfolio risk using exact Decimal arithmetic, actual Demo Equity and Available Balance, Bybit lot/tick filters, estimated round-trip costs, margin limits, drawdown controls, and reason-coded ALLOW/REJECT decisions.
argument-hint: "[risk function, sizing calculation, portfolio limit, or numeric edge case]"
---

# Risk Engine — exact sizing and portfolio limits

## Mission

Build an independent Risk Engine. It decides whether a proposed signal is permitted and what quantity fits the approved risk and margin budgets. It does not create signals, submit orders, or mutate exchange state.

## Source values

- Use current Bybit Demo account Equity and Available Balance.
- Do not use virtual balance, walletBalance alone, local assumptions, or Dashboard-calculated values as the authoritative account state.
- Reject if account values are missing, stale, inconsistent, non-finite, or non-positive.
- Use instrument metadata for qtyStep, minOrderQty, minNotionalValue, and tickSize.

## Initial limits

- Leverage maximum: 3x.
- Risk per trade: 0.50% of Equity.
- Maximum position margin: 10% of Equity.
- Maximum total portfolio margin: 30% of Equity.
- Maximum concurrent positions: 3.
- Maximum aggregate open risk: 1.50%.
- Daily loss limit: 2.0%.
- Maximum consecutive losses: 3.
- Cooldown after a loss: 180 seconds.

Do not confuse allocated margin with permitted loss. They are independent constraints. Do not increase leverage after gains.

## Exact risk calculation

Use Decimal from string inputs; never construct Decimal from binary floats. Keep price, quantity, fee rates, money, tick size, and quantity step in Decimal throughout the calculation.

The simple formula risk_amount / abs(entry - stop) is only a gross-loss upper bound and is not enough for the v2 requirement. Solve the quantity against conservative expected total loss at the stop:

- gross price loss from actual/expected entry to stop;
- entry fee and exit fee;
- spread and expected entry/exit slippage;
- expected funding when applicable.

For a linear contract, express each cost consistently as a per-unit loss or solve the full notional-dependent expression. Use taker fee assumptions for Market entry and Market exit unless account execution data supports another treatment. Add a safety buffer where the cost estimate has uncertainty.

Then calculate the independent maximum quantity allowed by margin: available/approved margin cap multiplied by leverage and divided by entry notional per unit. The final quantity is the minimum of risk-limited and margin-limited quantity.

## Exchange precision and validation order

1. Validate positive Equity, Available Balance, entry, stop, leverage, and costs.
2. Confirm stop direction is valid for Long/Short and distance is positive.
3. Compute quantity from risk budget including costs.
4. Cap quantity by per-position margin and total portfolio margin.
5. Cap by maximum open portfolio risk and position count.
6. Round quantity down to qtyStep using Decimal.
7. Validate minOrderQty and minNotionalValue. Reject rather than rounding up.
8. Recalculate worst-case loss, fees, margin, and portfolio risk using the rounded quantity.
9. Reject on any breach or if the result cannot be proven within all limits.
10. Return ALLOW with the exact quantity and a full breakdown, or REJECT with a stable reason code and diagnostics.

## Portfolio controls

- Include all currently open positions and their remaining potential loss to exchange-confirmed stops.
- Do not double-count a position or count an unfilled order as a filled position.
- Reconcile exposure and open risk against exchange state immediately before entry.
- Daily limit resets at UTC date boundary.
- Kill switch blocks new entries only while continuing position protection, exchange sync, and health monitoring.
- The baseline leaves daily-loss reference and unrealized-PnL treatment unresolved. Do not guess; surface a decision request.
- Consecutive loss accounting must use completed exchange trade outcomes, not transient position updates.

## Required tests

Use Decimal fixtures for long and short, fee/slippage inclusion, margin cap, total margin cap, aggregate risk cap, step rounding, min quantity, min notional, zero/negative values, stale/missing account values, UTC daily reset, consecutive loss cooldown, and kill-switch state. Include boundary tests at exactly each configured limit.

## Prohibitions

Never round quantity up. Never silently substitute default filters when Bybit metadata is unavailable. Never treat leverage as the risk budget. Never allow a small trade to exceed the configured risk because the exchange minimum size was rounded upward.
