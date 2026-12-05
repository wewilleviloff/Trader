from __future__ import annotations

import time
from typing import Optional

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger
from bybit_bot.market_data import get_session, get_instrument_info
from bybit_bot.risk_manager import round_qty, round_price

log = get_logger(__name__)
trade_log = get_logger("bybit_bot.trades")

MAX_RETRIES = 3
RETRY_DELAY = 1.0


def _retry(fn, *args, **kwargs):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = fn(*args, **kwargs)
            ret_code = result.get("retCode", -1)
            if ret_code == 0:
                return result
            log.warning(
                "API non-zero retCode=%s msg=%s (attempt %d/%d)",
                ret_code, result.get("retMsg"), attempt, MAX_RETRIES,
            )
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY * attempt)
        except Exception as e:
            log.error("API call error (attempt %d/%d): %s", attempt, MAX_RETRIES, e)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY * attempt)
    return None


def ensure_leverage(symbol: str, leverage: int | None = None) -> bool:
    session = get_session()
    lev = str(leverage if leverage is not None else cfg.leverage)
    try:
        resp = session.set_leverage(
            category=cfg.category,
            symbol=symbol,
            buyLeverage=lev,
            sellLeverage=lev,
        )
        if resp.get("retCode") == 0:
            log.info("Leverage set to %sx for %s", lev, symbol)
            return True
    except Exception as e:
        err_str = str(e)
        if "110043" in err_str:
            log.debug("Leverage already %sx for %s", lev, symbol)
            return True
        log.error("Failed to set leverage for %s: %s", symbol, err_str[:120])
    return False


def _get_lot_filters(symbol: str) -> tuple[float, float, float]:
    """Return (qty_step, tick_size, min_qty) for a symbol."""
    try:
        info = get_instrument_info(symbol)
        lot = info.get("lotSizeFilter", {})
        price_filter = info.get("priceFilter", {})
        qty_step = float(lot.get("qtyStep", "0.001"))
        tick_size = float(price_filter.get("tickSize", "0.01"))
        min_qty = float(lot.get("minOrderQty", qty_step))
        return qty_step, tick_size, min_qty
    except Exception as e:
        log.warning("Could not get instrument info for %s: %s", symbol, e)
        return 0.001, 0.01, 0.001


def _check_position_exists(symbol: str) -> Optional[dict]:
    """Check if a real position exists on the exchange after order placement."""
    session = get_session()
    try:
        resp = session.get_positions(category=cfg.category, symbol=symbol)
        for pos in resp["result"]["list"]:
            size = float(pos.get("size", 0))
            if size > 0:
                return pos
    except Exception as e:
        log.warning("Position check failed for %s: %s", symbol, e)
    return None


def get_exchange_closed_pnl(symbol: str, since_seconds: int = 300) -> Optional[dict]:
    """Fetch the most recent closed PnL record for symbol from Bybit.
    Returns dict with 'closedPnl', 'avgExitPrice', 'closedSize', 'side' or None.
    """
    session = get_session()
    try:
        start_ms = int((time.time() - since_seconds) * 1000)
        resp = session.get_closed_pnl(
            category=cfg.category,
            symbol=symbol,
            startTime=start_ms,
            limit=5,
        )
        records = resp.get("result", {}).get("list", [])
        if records:
            r = records[0]
            return {
                "closedPnl": float(r.get("closedPnl", 0)),
                "avgExitPrice": float(r.get("avgExitPrice", 0)),
                "avgEntryPrice": float(r.get("avgEntryPrice", 0)),
                "closedSize": float(r.get("closedSize", 0)),
                "side": r.get("side", ""),
            }
    except Exception as e:
        log.warning("get_closed_pnl failed for %s: %s", symbol, e)
    return None


def open_position(
    symbol: str,
    side: str,
    qty: float,
    sl_price: float,
    tp_price: float,
    leverage: int | None = None,
) -> Optional[dict]:
    """Open position. Returns dict with orderId, qty, entry_price or None."""
    qty_step, tick_size, min_qty = _get_lot_filters(symbol)
    qty = round_qty(qty, qty_step)

    if qty < min_qty:
        log.info("Qty %.6f < min %.6f for %s, using min qty", qty, min_qty, symbol)
        qty = min_qty

    sl_price = round_price(sl_price, tick_size)
    tp_price = round_price(tp_price, tick_size)

    if qty <= 0:
        log.error("Qty rounded to 0 for %s, aborting", symbol)
        return None

    if not ensure_leverage(symbol, leverage=leverage):
        return None

    session = get_session()

    log.info("PLACE_ORDER %s %s qty=%.6f SL=%.4f TP=%.4f", side, symbol, qty, sl_price, tp_price)

    # P1: Try market order WITH SL/TP inline
    tp_kwargs: dict = {}
    sl_order_type = getattr(cfg, "aggr_sl_order_type_per_symbol", {}).get(symbol, "STOP_MARKET")
    use_tpsl_partial = cfg.aggr_tp_limit_order or (sl_order_type == "STOP_LIMIT")

    if use_tpsl_partial:
        tp_kwargs["tpslMode"] = "Partial"
    if cfg.aggr_tp_limit_order:
        tp_kwargs["tpOrderType"] = "Limit"
        tp_kwargs["tpLimitPrice"] = str(tp_price)
        log.info("TP as Limit (maker) for %s @ %s", symbol, tp_price)
    if sl_order_type == "STOP_LIMIT":
        buf_pct = getattr(cfg, "aggr_sl_limit_buffer_pct", 0.1) / 100
        if side == "Buy":
            sl_limit = sl_price * (1 - buf_pct)  # sell at slightly worse when closing long
        else:
            sl_limit = sl_price * (1 + buf_pct)  # buy at slightly worse when closing short
        sl_limit = round_price(sl_limit, tick_size)
        tp_kwargs["slOrderType"] = "Limit"
        tp_kwargs["slLimitPrice"] = str(sl_limit)
        log.info("SL as Limit for %s @ %s (trigger %s)", symbol, sl_limit, sl_price)

    result = _retry(
        session.place_order,
        category=cfg.category,
        symbol=symbol,
        side=side,
        orderType="Market",
        qty=str(qty),
        stopLoss=str(sl_price),
        takeProfit=str(tp_price),
        slTriggerBy="MarkPrice",
        tpTriggerBy="MarkPrice",
        **tp_kwargs,
    )

    # Fallback 1: market order without SL/TP (testnet price validation issues)
    if result is None:
        log.info("Market+SL/TP failed for %s, trying market without SL/TP", symbol)
        result = _retry(
            session.place_order,
            category=cfg.category,
            symbol=symbol,
            side=side,
            orderType="Market",
            qty=str(qty),
        )

    # Fallback 2: limit IOC at last price (testnet orderbook issues)
    used_limit = False
    if result is None and cfg.testnet:
        from bybit_bot.market_data import get_klines
        df = get_klines(symbol, interval="5", limit=1)
        if not df.empty:
            limit_price = round_price(float(df["close"].iloc[-1]), tick_size)
            log.info("Market failed, trying limit IOC at %s for %s", limit_price, symbol)
            result = _retry(
                session.place_order,
                category=cfg.category,
                symbol=symbol,
                side=side,
                orderType="Limit",
                qty=str(qty),
                price=str(limit_price),
                timeInForce="IOC",
            )
            used_limit = True

    if result is None:
        log.error("FAILED to open %s %s qty=%s (all methods)", side, symbol, qty)
        return None

    order_id = result["result"].get("orderId", "unknown")

    # P0: Verify the position actually exists on the exchange
    time.sleep(1.0)
    pos_data = _check_position_exists(symbol)

    if pos_data is None:
        if used_limit:
            log.warning("IOC limit order not filled for %s — skipping (no phantom position)", symbol)
        else:
            log.warning("Order placed but no position found for %s — possible immediate SL", symbol)
        return None

    actual_qty = float(pos_data.get("size", qty))
    actual_entry = float(pos_data.get("avgPrice") or 0)
    actual_sl = float(pos_data.get("stopLoss") or 0)

    trade_log.info(
        "OPEN %s %s | qty=%.6f | entry=%.4f | SL=%s | TP=%s | orderId=%s",
        side, symbol, actual_qty, actual_entry, sl_price, tp_price, order_id,
    )

    # Set SL/TP if not already set (fallback orders)
    if actual_sl == 0:
        sl_tp_ok = modify_sl_tp(symbol, side, sl_price=sl_price, tp_price=tp_price, qty=actual_qty)
        if sl_tp_ok:
            trade_log.info("SL/TP set separately for %s | SL=%s | TP=%s", symbol, sl_price, tp_price)
        else:
            log.warning("SL/TP failed for %s — RISK: position unprotected!", symbol)

    return {
        "orderId": order_id,
        "qty": actual_qty,
        "entry_price": actual_entry,
    }


def close_position(symbol: str, side: str, qty: float) -> Optional[dict]:
    """Close a position. Returns dict with orderId, avgPrice, closedPnl or None."""
    qty_step, _, _ = _get_lot_filters(symbol)
    qty = round_qty(qty, qty_step)
    close_side = "Sell" if side == "Buy" else "Buy"

    session = get_session()
    result = _retry(
        session.place_order,
        category=cfg.category,
        symbol=symbol,
        side=close_side,
        orderType="Market",
        qty=str(qty),
        reduceOnly=True,
    )

    if result is None:
        log.error("FAILED to close %s %s qty=%s", close_side, symbol, qty)
        return None

    order_id = result["result"].get("orderId", "unknown")
    trade_log.info("CLOSE %s %s | qty=%s | orderId=%s", close_side, symbol, qty, order_id)

    fill_price = 0.0
    closed_pnl = 0.0
    time.sleep(0.5)
    for attempt in range(3):
        try:
            pnl_resp = session.get_closed_pnl(
                category=cfg.category, symbol=symbol, limit=5,
            )
            records = pnl_resp.get("result", {}).get("list", [])
            for r in records:
                if r.get("orderId") == order_id:
                    fill_price = float(r.get("avgExitPrice", 0))
                    closed_pnl = float(r.get("closedPnl", 0))
                    break
            if fill_price > 0:
                break
        except Exception as e:
            log.debug("get_closed_pnl attempt %d: %s", attempt + 1, e)
        time.sleep(0.5)

    if fill_price <= 0:
        try:
            exec_resp = session.get_executions(
                category=cfg.category, symbol=symbol, orderId=order_id, limit=5,
            )
            execs = exec_resp.get("result", {}).get("list", [])
            if execs:
                fill_price = float(execs[0].get("execPrice", 0))
                closed_pnl = float(execs[0].get("closedPnl", 0))
        except Exception as e:
            log.debug("get_executions fallback: %s", e)

    trade_log.info(
        "FILL %s %s | orderId=%s | fillPrice=%.6f | closedPnl=%.4f",
        close_side, symbol, order_id, fill_price, closed_pnl,
    )

    # Verify position is actually closed on exchange
    time.sleep(0.5)
    remaining = _check_position_exists(symbol)
    if remaining is not None:
        remaining_size = float(remaining.get("size", 0))
        log.error(
            "CLOSE VERIFICATION FAILED %s: position still open (size=%.6f) — keeping in tracker",
            symbol, remaining_size,
        )
        return None

    return {
        "orderId": order_id,
        "avgPrice": fill_price,
        "closedPnl": closed_pnl,
    }


def modify_sl_tp(
    symbol: str,
    side: str,
    sl_price: float | None = None,
    tp_price: float | None = None,
    qty: float | None = None,
) -> bool:
    qty_step, tick_size, _ = _get_lot_filters(symbol)
    session = get_session()

    kwargs: dict = {
        "category": cfg.category,
        "symbol": symbol,
        "positionIdx": 0,
    }
    if sl_price is not None:
        sl_rounded = round_price(sl_price, tick_size)
        kwargs["stopLoss"] = str(sl_rounded)
        kwargs["slTriggerBy"] = "MarkPrice"
        sl_order_type = getattr(cfg, "aggr_sl_order_type_per_symbol", {}).get(symbol, "STOP_MARKET")
        if sl_order_type == "STOP_LIMIT" and qty is not None:
            buf_pct = getattr(cfg, "aggr_sl_limit_buffer_pct", 0.1) / 100
            if side == "Buy":
                sl_limit = sl_price * (1 - buf_pct)
            else:
                sl_limit = sl_price * (1 + buf_pct)
            kwargs["slOrderType"] = "Limit"
            kwargs["slLimitPrice"] = str(round_price(sl_limit, tick_size))
            kwargs["tpslMode"] = "Partial"
            qty_str = str(round_qty(qty, qty_step))
            kwargs["slSize"] = qty_str
            kwargs["tpSize"] = qty_str  # Bybit requires tpSize=slSize for Partial
    if tp_price is not None:
        rounded_tp = str(round_price(tp_price, tick_size))
        kwargs["takeProfit"] = rounded_tp
        kwargs["tpTriggerBy"] = "MarkPrice"
        if cfg.aggr_tp_limit_order and qty is not None:
            kwargs["tpslMode"] = "Partial"
            kwargs["tpOrderType"] = "Limit"
            kwargs["tpLimitPrice"] = rounded_tp
            kwargs["tpSize"] = str(round_qty(qty, qty_step))

    result = _retry(session.set_trading_stop, **kwargs)
    if result is None:
        log.error("FAILED to modify SL/TP for %s", symbol)
        return False

    trade_log.info("MODIFY SL/TP %s %s | SL=%s TP=%s", side, symbol, sl_price, tp_price)
    return True
