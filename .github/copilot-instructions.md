# Trader repository instructions

## Source of truth and current state

- The target for new work is Trader v2, described in docs/TRADER_V2_BASELINE.md and the user's Trader v2 technical specification.
- The checked-in Python implementation is legacy code. It currently contains the older 1H/15M/5M strategy, RSI/MACD/divergence filters, partial exits, flip logic, and a configurable Live mode. Do not treat these as desired v2 behavior.
- When repository code, the old README, old planning documents, and the v2 baseline disagree, follow the v2 baseline for v2 work. Preserve legacy behavior only when explicitly asked.
- Before editing, inspect the actual callers, data structures, persistence, configuration, tests, and Dashboard contracts. Never assume a module behaves as its filename suggests.

## Non-negotiable v2 boundaries

- Python 3.12+, Bybit USDT Linear Perpetual, one Trend Pullback Scalper strategy, Bybit Demo Trading for account operations.
- Live trading is out of scope and must remain technically disabled. Do not add a Live switch, route, fallback, credential lookup, or deployment shortcut.
- Public market data may come from Bybit Mainnet streams; private account streams and all order/account operations must use Demo. Keep those environments explicitly separated.
- Do not add a backtesting engine, paper-trading engine, execution simulator, ML signal model, second strategy mode, or artificial confidence score.
- Do not place Demo orders or mutate an account during ordinary code editing, tests, hooks, or audits. An explicit user request is required for a Demo smoke test that creates or closes orders.
- No order may be considered safely opened until actual fills and exchange-confirmed SL/TP protection are reconciled. If protection cannot be confirmed, use the documented emergency-close path and verify the position is gone.
- On ambiguous order-create timeouts, inspect the original order by its client ID and reconcile executions before any retry. Never blindly resend.
- Exchange state is authoritative for positions, order status, fills, fees, and funding. Local state and SQLite are recoverable projections.
- Financial and exchange-step calculations use Decimal (or equivalent exact decimal arithmetic), with quantity rounding down. Never round quantity up to satisfy minimum order size.
- Fees, spread, slippage, and applicable funding must be included in expected execution cost and position risk. Market orders must be evaluated as taker by default unless actual account data proves otherwise.
- All confirmed signals use closed candles only. The forming candle must never create an entry signal.
- No entry from stale market data, stale account state, degraded connectivity, or an unhealthy execution subsystem.

## Architecture boundaries

- Strategy creates immutable decision data; it does not call Bybit or place orders.
- Risk Engine validates and sizes; it does not generate signals or execute orders.
- Order Manager performs exchange operations; it does not invent strategy decisions.
- Position Manager manages lifecycle and reconciliation; Dashboard does not mutate positions directly.
- One shared typed state provider is the source for API and Dashboard views.
- Backend owns all financial calculations. React renders backend values and must not independently reconstruct Net PnL, fees, risk, or account equity.
- Keep the existing React 19 / TypeScript / Vite / Tailwind / Zustand Dashboard. Improve existing components; do not replace the UI wholesale without an explicit request.
- Preserve existing SQLite data. Migrations must be additive, repeatable, and tested against a copy or temporary database.

## Engineering practices

- Read relevant modules and call sites before changing interfaces.
- Prefer small, reviewable changes and explicit typed models. Avoid broad rewrites that mix strategy, risk, execution, and presentation.
- Use async/threading patterns consistently with the existing runtime; do not introduce concurrent writers to shared state without synchronization.
- Treat all Bybit responses as untrusted external data: validate retCode, result shape, symbol, category, timestamps, and numeric fields.
- Add tests for pure logic, state transitions, rounding, retries, reconciliation, and failure paths. Tests must not connect to Bybit or use real credentials.
- Run focused checks first. For Python use Ruff and unittest/pytest only if configured. For Dashboard use npm run lint and npm run build.
- Do not claim a check passed unless it was actually run and its result inspected.
- Do not add dependencies without explaining the need and updating the correct dependency manifest and lockfile.
- Do not read, print, log, copy, commit, or expose .env, API keys, API secrets, tokens, or account identifiers. .env.example is safe only when it contains placeholders.
- Do not use destructive Git commands such as reset --hard, clean -fd, force push, or mass checkout/restore. Do not delete the SQLite journal or existing user data.
- Keep generated logs, caches, databases, credentials, and local configuration out of commits.

## Delivery format

For each implementation task, report:
1. What changed and why.
2. Files changed.
3. Tests/checks actually run and their results.
4. Remaining risks, unresolved specification ambiguities, and steps requiring explicit Demo-account authorization.

Use the specialized Skills in .github/skills when relevant. Use the custom agents in .github/agents for bounded independent work; do not delegate overlapping edits to multiple agents.
