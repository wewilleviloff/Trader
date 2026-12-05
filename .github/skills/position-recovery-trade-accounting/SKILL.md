---
name: position-recovery-trade-accounting
description: Implement Trader v2 position lifecycle, restart recovery, REST/WebSocket reconciliation, exchange-confirmed stop management, SQLite migrations, and trade accounting based on actual Bybit executions, commissions, funding, and Net PnL.
argument-hint: "[position lifecycle, recovery, journal, migration, or accounting issue]"
---

# Position recovery and trade accounting

## Mission

Maintain a recoverable local projection of exchange positions and produce an auditable journal from actual exchange events. The exchange is the source of truth.

## Position lifecycle

Track symbol, side, quantity, actual entry, mark/current price, exchange-confirmed SL/TP, ATR-at-entry, open time, order ID, journal ID, BE state, trailing level, peak price, unrealized PnL, and estimated costs as applicable.

- Receive positions/orders/executions/wallet changes via Private Demo WebSocket.
- Periodically reconcile with Demo REST.
- Do not infer a fill from an order acknowledgement.
- Deduplicate event processing using stable exchange IDs and sequence/timestamp data when available.
- Keep Long/Short logic symmetric.
- Use one manager for all positions. Remove legacy Flip, Partial TP, Stale Profit, and multiple close mechanisms from active v2 runtime.
- After +1R, move stop past entry by a fee/slippage-aware buffer and confirm on exchange.
- After +1.5R, ATR trailing may begin; it must only tighten risk and every change must be confirmed.
- At 30 minutes, execute the defined Market time stop if the position remains open.
- Never widen SL or silently claim an unconfirmed stop update.

## Restart recovery

1. Start in a non-entry-ready state.
2. Fetch Demo account open positions, active orders, executions, and actual SL/TP state.
3. Reconstruct each exchange position and its manager state.
4. Reconcile with local journal rows using signal/order/execution identifiers.
5. Create a missing journal record when an exchange position exists without one, but do not create duplicates.
6. Detect orphaned local open trades with no exchange position and close/reconcile their local lifecycle using exchange evidence.
7. Re-enable entry processing only after reconciliation and market-data health pass.

An exchange position missing in local memory must be recovered, never ignored.

## SQLite journal

- Preserve the existing database and historical rows.
- Use additive, repeatable migrations; never drop/recreate the journal to simplify a schema change.
- Keep a backup/rollback procedure for migration.
- Handle concurrent access between trading runtime and API/Dashboard. Use short transactions, explicit connection policy, and appropriate WAL/busy-timeout behavior.
- Store signal ID, strategy version, planned and actual entry, actual exit, quantity, stop/target, entry/exit order IDs, execution times, hold duration, gross PnL, each fee, funding, Net PnL, spread/slippage, R multiple, MFE/MAE, close reason, and status as specified by the v2 baseline.
- Actual fees and fills must come from Bybit execution/account records. Do not substitute fixed maker/taker assumptions for realized results.
- Store exact financial values without silently losing precision; define storage precision/serialization and test round trips.

## Accounting

- Net PnL must reconcile to exchange closed-PnL / execution records, actual entry and exit commissions, and funding where applicable.
- Distinguish realized and unrealized PnL, estimated and actual fees, and gross and net values.
- Make partial fills and multiple executions aggregate deterministically.
- Use idempotent journal writes so reconnect/replay does not create duplicate trades.
- Dashboard reads prepared backend values and never recomputes authoritative PnL.

## Required tests

Test recovery with no local row, duplicate local rows, orphan local row, partial fills, duplicate/replayed executions, multiple fees, funding, partial close, restart after BE/trailing, rejected stop amendment, concurrent journal/API access, schema migration on a copy, and rollback behavior.
