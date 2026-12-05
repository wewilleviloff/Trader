from __future__ import annotations

import signal
import sys
import time
from datetime import datetime, timezone

from bybit_bot.config import cfg
from bybit_bot.dashboard import render_dashboard
from bybit_bot.logger import setup_logging, get_logger
from bybit_bot.market_data import get_wallet_balance, get_session
from bybit_bot.order_manager import open_position
from bybit_bot.position_manager import FlipRequest, PositionManager, TrackedPosition
from bybit_bot.risk_manager import (
    can_open_position,
    check_total_exposure,
    calculate_position_size,
)
from bybit_bot.scanner import scan_pairs, check_correlation, PairScore
from bybit_bot.strategy import generate_signal
from bybit_bot.trade_journal import get_stats
from bybit_bot.websocket_client import WsClient

log = get_logger(__name__)

_running = True


def _shutdown(signum, frame):
    global _running
    log.info("Shutdown signal received (%s), stopping...", signum)
    _running = False


def _get_mark_prices(symbols: list[str]) -> dict[str, float]:
    session = get_session()
    prices: dict[str, float] = {}
    try:
        resp = session.get_tickers(category=cfg.category)
        for t in resp["result"]["list"]:
            if t["symbol"] in symbols:
                prices[t["symbol"]] = float(t.get("markPrice", t.get("lastPrice", 0)))
    except Exception as e:
        log.warning("Failed to fetch mark prices: %s", e)
    return prices


def run_cycle(
    pos_mgr: PositionManager,
    cycle_count: int,
) -> list[PairScore]:
    log.info("=== Cycle #%d started ===", cycle_count)

    balance = get_wallet_balance()
    log.info("Wallet balance: $%.2f", balance)

    if balance <= 0:
        log.error("Zero or negative balance, skipping cycle")
        return []

    pos_mgr.sync_with_exchange()

    pos_mgr.check_trailing_stops()
    pos_mgr.check_timeouts()

    flip_requests = pos_mgr.check_position_reeval()
    for fr in flip_requests:
        if not can_open_position(pos_mgr.count):
            log.info("FLIP %s: skipped — max positions reached", fr.symbol)
            continue
        used_margin = pos_mgr.used_margin()
        if not check_total_exposure(used_margin, balance):
            log.info("FLIP %s: skipped — exposure limit", fr.symbol)
            continue
        qty = calculate_position_size(balance, fr.signal.entry_price, fr.signal.sl_price, symbol=fr.symbol)
        if qty <= 0:
            log.warning("FLIP %s: qty=0, skipping", fr.symbol)
            continue
        result = open_position(
            symbol=fr.symbol,
            side=fr.new_side,
            qty=qty,
            sl_price=fr.signal.sl_price,
            tp_price=fr.signal.tp_price,
        )
        if result is not None:
            new_pos = TrackedPosition(
                symbol=fr.symbol,
                side=fr.new_side,
                qty=result["qty"],
                entry_price=result["entry_price"] or fr.signal.entry_price,
                sl_price=fr.signal.sl_price,
                tp_price=fr.signal.tp_price,
                atr=fr.signal.atr,
                signal_strength=fr.signal.strength,
                rsi_at_entry=fr.signal.rsi_at_entry,
                trend_direction=fr.signal.trend_direction,
                flip_count=1,
                last_flip_time=time.time(),
            )
            pos_mgr.add(new_pos)
            log.info(
                "FLIP_OPENED %s %s qty=%.6f (was %s, PnL $%.2f)",
                fr.new_side, fr.symbol, result["qty"],
                "Buy" if fr.new_side == "Sell" else "Sell", fr.old_pnl_usd,
            )

    pos_mgr.tick_cooldowns()

    scanner_results = scan_pairs()

    existing_dirs = {
        pos.symbol: pos.side for pos in pos_mgr.all_positions()
    }

    signals_count = 0
    opened_count = 0

    for pair_score in scanner_results:
        symbol = pair_score.symbol

        if symbol in pos_mgr.symbols:
            log.debug("%s: already in position, skipping", symbol)
            continue

        if pos_mgr.is_on_cooldown(symbol):
            continue

        if pos_mgr.is_max_entries(symbol):
            continue

        if not can_open_position(pos_mgr.count):
            log.info("Max positions reached, stopping signal search")
            break

        used_margin = pos_mgr.used_margin()
        if not check_total_exposure(used_margin, balance):
            log.info("Exposure limit reached, stopping signal search")
            break

        sig = generate_signal(symbol)
        if sig is None:
            continue

        signals_count += 1

        # Correlation filter
        direction = "long" if sig.side.value == "Buy" else "short"
        if check_correlation(symbol, pos_mgr.symbols, direction, existing_dirs):
            log.info("%s: skipped by correlation filter", symbol)
            continue

        qty = calculate_position_size(balance, sig.entry_price, sig.sl_price, symbol=symbol)
        if qty <= 0:
            log.warning("Calculated qty=0 for %s, skipping", symbol)
            continue

        result = open_position(
            symbol=sig.symbol,
            side=sig.side.value,
            qty=qty,
            sl_price=sig.sl_price,
            tp_price=sig.tp_price,
        )

        if result is not None:
            opened_count += 1
            pos_mgr.add(TrackedPosition(
                symbol=sig.symbol,
                side=sig.side.value,
                qty=result["qty"],
                entry_price=result["entry_price"] or sig.entry_price,
                sl_price=sig.sl_price,
                tp_price=sig.tp_price,
                atr=sig.atr,
                signal_strength=sig.strength,
                rsi_at_entry=sig.rsi_at_entry,
                trend_direction=sig.trend_direction,
            ))

    log.info(
        "=== Cycle #%d finished | checked=%d signals=%d opened=%d positions=%d ===",
        cycle_count, len(scanner_results), signals_count, opened_count, pos_mgr.count,
    )
    return scanner_results


def main() -> None:
    setup_logging()

    # Route to aggressive mode if configured
    if cfg.strategy_mode == "aggressive":
        from bybit_bot.aggressive import aggressive_main_loop
        aggressive_main_loop()
        return

    log.info("Bybit Trading Bot starting (STANDARD mode)...")
    log.info(
        "Config: testnet=%s, leverage=%dx, position_size=%.0f%%, max_positions=%d, "
        "SL_ATR=%.1f/%.1f(high_vol), TP_RR=%.1f, profit_target=$%.0f, 1m_refinement=%s, "
        "flip=%s (hold=%ds, loss=%.1f%%, str=%.2f, max=%d)",
        cfg.testnet, cfg.leverage, cfg.position_size_pct * 100, cfg.max_positions,
        cfg.sl_atr_multiplier, cfg.sl_atr_multiplier_high_vol, cfg.tp_rr_ratio,
        cfg.profit_target_close_usd, cfg.use_1m_refinement,
        cfg.use_position_flip, cfg.flip_min_hold_seconds, cfg.flip_min_loss_pct,
        cfg.flip_min_strength, cfg.flip_max_per_symbol,
    )

    if not cfg.api_key or not cfg.api_secret:
        log.error("API keys not configured! Set BYBIT_API_KEY and BYBIT_API_SECRET in .env")
        sys.exit(1)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    ws = WsClient()
    pos_mgr = PositionManager()
    cycle_count = 0
    last_scanner: list[PairScore] = []
    last_cycle_time: datetime | None = None

    try:
        ws.connect_private()
        ws.subscribe_positions(lambda msg: log.debug("WS position: %s", msg))
        ws.subscribe_orders(lambda msg: log.debug("WS order: %s", msg))
    except Exception as e:
        log.warning("WebSocket connection failed (non-critical): %s", e)

    log.info("Bot ready. First cycle starts now.")

    while _running:
        try:
            cycle_count += 1
            last_scanner = run_cycle(pos_mgr, cycle_count)
            last_cycle_time = datetime.now(timezone.utc)

            balance = get_wallet_balance()
            mark_prices = _get_mark_prices(pos_mgr.symbols)

            stats = get_stats()

            render_dashboard(
                balance=balance,
                positions=pos_mgr.all_positions(),
                mark_prices=mark_prices,
                scanner_results=last_scanner,
                last_cycle=last_cycle_time,
                cycle_count=cycle_count,
                stats=stats,
            )

        except Exception as e:
            log.exception("Cycle error: %s", e)

        wait_start = time.time()
        while _running and (time.time() - wait_start) < cfg.cycle_interval_seconds:
            time.sleep(1)

    log.info("Shutting down gracefully...")
    ws.close()
    log.info("Bot stopped.")


if __name__ == "__main__":
    main()
