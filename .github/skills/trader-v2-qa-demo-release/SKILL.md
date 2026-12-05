---
name: trader-v2-qa-demo-release
description: Validate Trader v2 changes using focused unit tests, static analysis, API contract checks, SQLite migration checks, Dashboard lint/build, operational health checks, and explicitly authorized Bybit Demo smoke tests. No backtests or paper trading.
argument-hint: "[changed modules, acceptance section, or release candidate]"
---

# Trader v2 QA and Demo release

## Mission

Produce a truthful, reproducible readiness report. The project excludes backtesting and paper trading, but still requires unit, contract, migration, failure-path, and Demo integration checks.

## Scope boundaries

- Never add or run a backtesting engine, paper-trading engine, or internal order simulator.
- Unit tests must not connect to Bybit, read real .env credentials, or place orders.
- A Demo smoke test that creates, modifies, or closes an order changes account state and requires an explicit user request. Do not infer permission from a request to “test”, “check”, or “verify” code.
- Never test Live Trading. Live remains disabled.

## Procedure

1. Read the v2 baseline and identify affected acceptance sections.
2. Inspect changed files and their direct callers. Build a focused verification matrix.
3. Run Ruff on changed Python files or the configured Python package scope.
4. Run standard-library unittest or the repository's configured test runner. Do not introduce a test framework solely for convenience.
5. Test pure strategy and risk logic with deterministic fixtures.
6. Test REST/WebSocket behavior using mocks/fixtures, including stale data, partial fills, retries, duplicate events, reconnection, and malformed payloads.
7. Test SQLite migrations on a disposable copy or temporary database; verify old rows remain intact.
8. For API changes, test authentication, authorization, validation errors, stale state, and response models.
9. For Dashboard changes, run npm run lint and npm run build from dashboard.
10. For operational checks, verify config validation, Demo environment routing, startup synchronization, health states, graceful shutdown, and recovery behavior.
11. Only after explicit authorization, run a narrowly scoped Demo smoke test with stated symbols, quantity, maximum exposure, order lifecycle, and cleanup plan.
12. Record exact commands, exit codes, test counts, skipped checks, and evidence. Never say “all tests pass” when only a subset ran.

## Acceptance report

For each applicable acceptance group, report PASS, FAIL, BLOCKED, or NOT RUN:
- startup and Demo environment separation;
- closed-candle strategy and rejection reasons;
- risk sizing, fee-aware worst-case loss, and portfolio limits;
- order idempotency, actual fill data, and exchange-side protection;
- position lifecycle, BE, trailing, time stop, and recovery;
- SQLite migrations and actual trade accounting;
- Dashboard API, auth, financial values, and controls;
- WebSocket/REST health, stale-data blocking, reconnect, and shutdown.

Include residual risks and the next smallest verification step.
