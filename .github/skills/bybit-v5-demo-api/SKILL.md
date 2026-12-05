---
name: bybit-v5-demo-api
description: Design, implement, or review Bybit V5 REST and WebSocket integrations for Trader v2, including Demo Trading, public Mainnet market data, instrument metadata, account streams, error handling, and reconnect behavior.
argument-hint: "[API module, endpoint, stream, or integration task]"
---

# Bybit V5 Demo API engineering

## Mission

Implement a typed, testable adapter for Bybit V5 that keeps public market data and Demo account operations correctly separated. Consult the current official Bybit V5 documentation and the installed pybit version before coding. Never invent endpoint parameters, response fields, retCodes, topic names, or SDK behavior.

## Environment boundaries

- REST account and order operations must use Bybit Demo Trading.
- Private account WebSocket streams must use the Demo private endpoint.
- Public market data is permitted from the Mainnet public endpoint, as required by the v2 baseline.
- Do not infer that enabling Demo for a private session also configures public streams correctly. Inspect the pybit implementation/signature and verify the actual endpoint selection for public and private connections separately.
- The current legacy market_data.py conditionally sets demo=True for HTTP, while websocket_client.py builds shared kwargs for public/private. Audit that behavior; do not copy it blindly.
- Do not introduce a Live account path or Live credentials into v2. Public Mainnet market data is not permission to send orders to Mainnet.
- Use REST for Demo order placement. Do not add WebSocket Trade order submission.

## Implementation procedure

1. Identify the exact pybit version range in requirements.txt and inspect its installed/public API surface where possible.
2. Verify the official Bybit V5 documentation for every endpoint/topic used. Record the endpoint, category, required fields, response shape, and applicable rate limits.
3. Centralize environment selection in one connector/factory. Make public Mainnet market-data configuration and Demo private/account configuration explicit and separately testable.
4. Use category=linear for USDT Linear Perpetual instruments. Validate symbols and instrument status before requesting account or order operations.
5. Normalize raw Bybit payloads into typed internal models. Validate retCode, retMsg, result, list shape, symbol, category, timestamps, and numeric fields. Treat empty, partial, malformed, and stale results as errors or unavailable data, not as valid zeros.
6. Centralize request timeouts, retry classification, rate-limit handling, and observability. Retry safe reads with bounded backoff. Never blindly retry non-idempotent order creation after an ambiguous timeout.
7. Cache instrument metadata with an explicit refresh policy. Retain qtyStep, minOrderQty, minNotionalValue, tickSize, trading status, and relevant price/lot filters using Decimal.
8. For public WebSocket: support ticker, orderbook, and 1m/5m/15m kline topics; track last message time, sequence/update metadata when provided, subscription state, heartbeat, reconnect, and resubscribe.
9. For private Demo WebSocket: support positions, orders, executions, and wallet. Reconcile state after reconnect; WebSocket events are not a substitute for periodic REST reconciliation.
10. Expose a health/freshness snapshot. The trading engine must block new entries when required public/private feeds or REST account state are stale.
11. Keep SDK-specific code inside the adapter. Strategy, Risk, Dashboard, and journal must consume normalized models, not pybit response dictionaries.

## Required tests

Use mocked HTTP/WS boundaries or fixture payloads. Test success, non-zero retCode, missing result fields, empty list, malformed numeric data, rate-limit response, timeout, reconnect, duplicate events, and stale-feed detection. Do not make real network calls in unit tests.

## Review checklist

- Public Mainnet data is not mixed with Demo private/account state.
- No Live trading endpoint or account-credential fallback exists.
- All account/order calls are Demo.
- Instrument constraints are sourced from Bybit metadata, not hard-coded defaults.
- Market data timestamps and candle closure are validated.
- Retries are bounded and operation-aware.
- Logs never contain API keys, signatures, secrets, or full authentication headers.
