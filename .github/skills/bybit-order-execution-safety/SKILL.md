---
name: bybit-order-execution-safety
description: Implement or audit safe Bybit Demo order execution for Trader v2: unique client order IDs, ambiguous-timeout reconciliation, partial fills, exchange-side SL/TP, reduceOnly closes, idempotent operations, and verified protection.
argument-hint: "[order flow, timeout, fill, protection, or close path]"
---

# Bybit order execution safety

## Mission

Implement Order Manager as a thin, conservative exchange adapter. It executes a previously approved intent; it does not make strategy or risk decisions.

## Mandatory state machine

Represent order lifecycle explicitly, including at minimum: CREATED/SUBMITTING, NEW, PARTIALLY_FILLED, FILLED, CANCELLED, REJECTED, UNKNOWN/RECONCILING, and CLOSED where appropriate. Do not flatten uncertainty into success or failure.

## Entry flow

1. Revalidate Demo mode, connector health, quote/account freshness, symbol tradability, order size, risk approval, and absence of an already-open conflicting position.
2. Create one deterministic unique orderLinkId for the entry attempt and persist the intent before or atomically with submission.
3. Submit the Market order through Demo REST. A successful Create Order response is an acknowledgement, not proof of execution.
4. On normal response, reconcile using Private WebSocket events plus REST order status and executions.
5. Handle partial fill, no fill, reject, cancel, delayed update, duplicate event, and out-of-order event cases.
6. Derive actual average entry price and actual executed quantity from exchange executions; do not assume requested quantity or last traded price.
7. Set SL/TP using exchange-side protection after confirmed filled quantity and actual average entry.
8. Read the resulting position/protection state back from Bybit and confirm exact side, size, stop, and target.
9. Only then publish the position as protected/active to the shared state and journal.
10. If protection cannot be established or verified, immediately close the filled quantity using reduceOnly, reconcile the close, and raise a critical operational event if the position remains.

## Ambiguous timeout and idempotency

- A network timeout after Create Order produces UNKNOWN, not an automatic retry.
- First query by orderLinkId using the appropriate Bybit V5 endpoint; then inspect order history, executions, and live Demo position state.
- Retry only after proving that the original order was not accepted or executed and after rechecking risk and quote freshness.
- A unique orderLinkId is a correlation/idempotency key for reconciliation; do not assume it guarantees server-side exactly-once behavior.
- Deduplicate WebSocket events and ensure repeated client commands do not create duplicate orders.

## Exit and protection flow

- Centralize every close path through one execution mechanism.
- Use reduceOnly for position-closing orders.
- Use Market TP/SL as specified; do not add Stop-Limit or unprotected entry fallback.
- A close response is not proof of a flat position. Verify position absence through the exchange.
- For partial fills during close, reconcile remaining size and continue safely without exceeding the original close intent.
- SL amendments may only reduce risk. Confirm every amendment at the exchange before changing local state.
- Treat exchange rejections, price/quantity precision errors, rate limits, trigger direction errors, and position-index mismatches as typed outcomes.

## Failure handling

- On REST outage, stale quote, disconnected private feed, or uncertain account state, block new entries.
- Do not disable existing protection just because the bot is paused or degraded.
- Never log secrets, request signatures, authentication headers, or complete private payloads.
- Preserve enough structured audit information to correlate signal ID, orderLinkId, exchange order ID, executions, position, and journal record.

## Required tests

Mock every exchange boundary. Cover accepted-but-not-filled, full fill, partial fill, delayed fill, duplicate/out-of-order WS events, timeout after exchange acceptance, proven-not-accepted retry, protection success/rejection/timeout, emergency close, reduceOnly, partial exit, and verified flat state. No unit test may submit a real order.
