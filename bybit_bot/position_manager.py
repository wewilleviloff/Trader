from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger
from bybit_bot.market_data import get_session
from bybit_bot.order_manager import close_position, modify_sl_tp
from bybit_bot.strategy import generate_signal

log = get_logger(__name__)
trade_log = get_logger("bybit_bot.trades")

COOLDOWN_CYCLES = 3
MAX_ENTRIES_PER_SYMBOL = 2


@dataclass
class FlipRequest:
    symbol: str
    new_side: str        # "Buy" or "Sell"
    signal: object       # Signal dataclass from strategy
    old_pnl_usd: float
    old_pnl_pct: float


@dataclass
class TrackedPosition:
    symbol: str
    side: str            # "Buy" or "Sell"
    qty: float
    entry_price: float
    sl_price: float
    tp_price: float
    atr: float
    opened_at: float = field(default_factory=time.time)
    breakeven_moved: bool = False
    # Phase 1.1: journal context
    signal_strength: float = 0.0
    rsi_at_entry: float = 0.0
    trend_direction: str = ""
    # Phase 3.1: partial TP tracking
    original_qty: float = 0.0
    partial_closed: bool = False
    # Flip tracking
    flip_count: int = 0
    last_flip_time: float = 0.0

    def __post_init__(self):
        if self.original_qty == 0.0:
            self.original_qty = self.qty


class PositionManager:
    def __init__(self):
        self._positions: dict[str, TrackedPosition] = {}
        self._cooldowns: dict[str, int] = {}
        self._entry_counts: dict[str, int] = {}

    @property
    def count(self) -> int:
        return len(self._positions)

    @property
    def symbols(self) -> list[str]:
        return list(self._positions.keys())

    def get(self, symbol: str) -> Optional[TrackedPosition]:
        return self._positions.get(symbol)

    def all_positions(self) -> list[TrackedPosition]:
        return list(self._positions.values())

    def is_on_cooldown(self, symbol: str) -> bool:
        remaining = self._cooldowns.get(symbol, 0)
        if remaining > 0:
            log.debug("%s on cooldown (%d cycles left)", symbol, remaining)
            return True
        return False

    def is_max_entries(self, symbol: str) -> bool:
        count = self._entry_counts.get(symbol, 0)
        if count >= MAX_ENTRIES_PER_SYMBOL:
            log.debug("%s max re-entries reached (%d/%d)", symbol, count, MAX_ENTRIES_PER_SYMBOL)
            return True
        return False

    def tick_cooldowns(self) -> None:
        expired = []
        for sym, remaining in self._cooldowns.items():
            if remaining <= 1:
                expired.append(sym)
            else:
                self._cooldowns[sym] = remaining - 1
        for sym in expired:
            del self._cooldowns[sym]
            log.debug("Cooldown expired for %s", sym)

    def add(self, pos: TrackedPosition) -> None:
        self._positions[pos.symbol] = pos
        self._entry_counts[pos.symbol] = self._entry_counts.get(pos.symbol, 0) + 1

        from bybit_bot.trade_journal import record_open
        record_open(
            symbol=pos.symbol,
            side=pos.side,
            entry_price=pos.entry_price,
            qty=pos.qty,
            signal_strength=pos.signal_strength,
            rsi_at_entry=pos.rsi_at_entry,
            atr_at_entry=pos.atr,
            trend_direction=pos.trend_direction,
        )

        log.info(
            "Tracking position: %s %s qty=%.6f entry=%.4f str=%.2f (entry #%d)",
            pos.side, pos.symbol, pos.qty, pos.entry_price, pos.signal_strength,
            self._entry_counts[pos.symbol],
        )

    def remove(self, symbol: str) -> None:
        if symbol in self._positions:
            del self._positions[symbol]
            log.info("Removed tracking for %s", symbol)

    def _log_close_pnl(self, pos: TrackedPosition, mark_price: float, closed_by: str = "") -> None:
        if pos.entry_price <= 0 or mark_price <= 0:
            return
        if pos.side == "Buy":
            pnl = (mark_price - pos.entry_price) * pos.qty
            pnl_pct = ((mark_price - pos.entry_price) / pos.entry_price) * 100 * cfg.leverage
        else:
            pnl = (pos.entry_price - mark_price) * pos.qty
            pnl_pct = ((pos.entry_price - mark_price) / pos.entry_price) * 100 * cfg.leverage

        result = "PROFIT" if pnl >= 0 else "LOSS"
        trade_log.info(
            "CLOSED %s %s %s | entry=%.4f exit~%.4f | PnL=%.2f USD (%.1f%%) | held %.0fs | by=%s",
            result, pos.side, pos.symbol,
            pos.entry_price, mark_price,
            pnl, pnl_pct,
            time.time() - pos.opened_at,
            closed_by or "exchange",
        )

        from bybit_bot.trade_journal import record_close
        record_close(
            symbol=pos.symbol,
            side=pos.side,
            exit_price=mark_price,
            pnl_usd=pnl,
            pnl_pct=pnl_pct,
            closed_by=closed_by,
        )

        if pnl < 0:
            self._cooldowns[pos.symbol] = COOLDOWN_CYCLES
            log.info("Cooldown set for %s (%d cycles) after loss", pos.symbol, COOLDOWN_CYCLES)

    def sync_with_exchange(self) -> None:
        session = get_session()
        try:
            resp = session.get_positions(category=cfg.category, settleCoin="USDT")
            exchange_positions = resp["result"]["list"]
        except Exception as e:
            log.error("Failed to sync positions: %s", e)
            return

        exchange_map: dict[str, dict] = {}
        for pos_data in exchange_positions:
            size = float(pos_data.get("size", 0))
            if size == 0:
                continue
            exchange_map[pos_data["symbol"]] = pos_data

        for symbol in list(exchange_map.keys()):
            if symbol not in self._positions:
                pos_data = exchange_map[symbol]
                self._positions[symbol] = TrackedPosition(
                    symbol=symbol,
                    side=pos_data["side"],
                    qty=float(pos_data.get("size", 0)),
                    entry_price=float(pos_data.get("avgPrice") or 0),
                    sl_price=float(pos_data.get("stopLoss") or 0),
                    tp_price=float(pos_data.get("takeProfit") or 0),
                    atr=0.0,
                )
                log.info("Synced untracked position: %s %s", pos_data["side"], symbol)

            # Sync actual qty from exchange (may differ after partial close)
            tracked = self._positions[symbol]
            exch_qty = float(exchange_map[symbol].get("size", 0))
            if abs(tracked.qty - exch_qty) > 1e-8:
                tracked.qty = exch_qty

        closed = [s for s in self._positions if s not in exchange_map]
        for s in closed:
            pos = self._positions[s]
            try:
                resp2 = session.get_tickers(category=cfg.category, symbol=s)
                items = resp2["result"]["list"]
                mark = float(items[0].get("markPrice") or items[0].get("lastPrice", 0)) if items else 0
            except Exception:
                mark = 0

            closed_by = ""
            if pos.sl_price > 0 and mark > 0:
                if pos.side == "Buy" and mark <= pos.sl_price:
                    closed_by = "sl"
                elif pos.side == "Sell" and mark >= pos.sl_price:
                    closed_by = "sl"
            if pos.tp_price > 0 and mark > 0 and not closed_by:
                if pos.side == "Buy" and mark >= pos.tp_price:
                    closed_by = "tp"
                elif pos.side == "Sell" and mark <= pos.tp_price:
                    closed_by = "tp"

            self._log_close_pnl(pos, mark, closed_by=closed_by)
            self.remove(s)

    def check_trailing_stops(self) -> None:
        """Two-stage trailing: partial TP at 1x RR, then trail SL after BE."""
        session = get_session()
        for pos in list(self._positions.values()):
            try:
                resp = session.get_positions(
                    category=cfg.category, symbol=pos.symbol,
                )
                items = resp["result"]["list"]
                if not items:
                    continue
                current_data = items[0]
                mark_price = float(current_data.get("markPrice", 0))
            except Exception as e:
                log.warning("Trailing stop check error for %s: %s", pos.symbol, e)
                continue

            if mark_price <= 0:
                continue

            sl_distance = abs(pos.entry_price - pos.sl_price)
            if sl_distance <= 0:
                continue

            if pos.side == "Buy":
                profit_distance = mark_price - pos.entry_price
                profit_usd = profit_distance * pos.qty
            else:
                profit_distance = pos.entry_price - mark_price
                profit_usd = profit_distance * pos.qty

            tp_distance = abs(pos.tp_price - pos.entry_price) if pos.tp_price > 0 else 0

            # Stale profit close: time-decaying TP threshold
            if cfg.use_stale_profit_close and profit_distance > 0 and tp_distance > 0:
                held_minutes = (time.time() - pos.opened_at) / 60.0
                threshold_pct = None
                tier_label = ""

                if held_minutes >= cfg.stale_tier3_minutes:
                    threshold_pct = cfg.stale_tier3_tp_pct
                    tier_label = f">{cfg.stale_tier3_minutes:.0f}m"
                elif held_minutes >= cfg.stale_tier2_minutes:
                    threshold_pct = cfg.stale_tier2_tp_pct
                    tier_label = f">{cfg.stale_tier2_minutes:.0f}m"
                elif held_minutes >= cfg.stale_tier1_minutes:
                    threshold_pct = cfg.stale_tier1_tp_pct
                    tier_label = f">{cfg.stale_tier1_minutes:.0f}m"

                if threshold_pct is not None and profit_distance >= tp_distance * threshold_pct:
                    log.info(
                        "STALE_CLOSE %s: held %.1fm, profit $%.2f (%.0f%% of TP) — closing [%s]",
                        pos.symbol, held_minutes, profit_usd,
                        (profit_distance / tp_distance) * 100, tier_label,
                    )
                    trade_log.info(
                        "STALE CLOSE %s %s | profit $%.2f | held %.1fm | %.0f%% of TP | tier=%s",
                        pos.side, pos.symbol, profit_usd, held_minutes,
                        (profit_distance / tp_distance) * 100, tier_label,
                    )
                    close_position(pos.symbol, pos.side, pos.qty)
                    self._log_close_pnl(pos, mark_price, closed_by="stale_profit")
                    self.remove(pos.symbol)
                    continue

            # Stage 0: Profit-based partial close (lock in when +$30)
            if not pos.partial_closed and profit_usd >= cfg.profit_target_close_usd:
                close_qty = round(pos.original_qty * cfg.partial_tp_pct, 6)
                if close_qty > 0 and close_qty < pos.qty:
                    result = close_position(pos.symbol, pos.side, close_qty)
                    if result:
                        pos.partial_closed = True
                        pos.qty -= close_qty
                        log.info(
                            "PARTIAL_TP %s: closed 50%% at +$%.0f profit, qty %.6f remaining",
                            pos.symbol, profit_usd, pos.qty,
                        )
                        trade_log.info(
                            "PARTIAL TP %s %s | profit $%.0f | closed %.6f (50%%) | remaining %.6f",
                            pos.side, pos.symbol, profit_usd, close_qty, pos.qty,
                        )
                        new_sl = pos.entry_price
                        ok = modify_sl_tp(pos.symbol, pos.side, sl_price=new_sl)
                        if ok:
                            pos.sl_price = new_sl
                            pos.breakeven_moved = True
                            trade_log.info("SL -> BE after partial TP %s %s", pos.side, pos.symbol)
                        continue

            # Stage 1: Partial TP at partial_tp_rr (e.g. 1x RR)
            partial_target = sl_distance * cfg.partial_tp_rr
            if not pos.partial_closed and profit_distance >= partial_target:
                close_qty = round(pos.original_qty * cfg.partial_tp_pct, 6)
                if close_qty > 0 and close_qty < pos.qty:
                    result = close_position(pos.symbol, pos.side, close_qty)
                    if result:
                        pos.partial_closed = True
                        pos.qty -= close_qty
                        log.info(
                            "PARTIAL_TP %s: closed 50%% at 1x RR, qty %.6f remaining",
                            pos.symbol, pos.qty,
                        )
                        trade_log.info(
                            "PARTIAL TP %s %s | closed %.6f (%.0f%%) | remaining %.6f",
                            pos.side, pos.symbol, close_qty, cfg.partial_tp_pct * 100, pos.qty,
                        )
                        # Move SL to breakeven
                        new_sl = pos.entry_price
                        ok = modify_sl_tp(pos.symbol, pos.side, sl_price=new_sl)
                        if ok:
                            pos.sl_price = new_sl
                            pos.breakeven_moved = True
                            trade_log.info("SL -> BE after partial TP %s %s", pos.side, pos.symbol)

            # Stage 2: Trail SL in steps after BE
            elif pos.breakeven_moved and profit_distance > 0:
                trail_step = sl_distance * cfg.trailing_step_rr
                steps = int(profit_distance / trail_step) if trail_step > 0 else 0
                if steps >= 2:
                    if pos.side == "Buy":
                        new_sl = pos.entry_price + (steps - 1) * trail_step
                    else:
                        new_sl = pos.entry_price - (steps - 1) * trail_step
                    if abs(new_sl - pos.sl_price) > trail_step * 0.3:
                        ok = modify_sl_tp(pos.symbol, pos.side, sl_price=new_sl)
                        if ok:
                            pos.sl_price = new_sl
                            rr = abs(new_sl - pos.entry_price) / sl_distance
                            log.debug(
                                "TRAILING_SL %s: SL moved to %.4f (%.1fx RR)",
                                pos.symbol, new_sl, rr,
                            )
                            trade_log.info(
                                "TRAIL SL %s %s | new SL=%.4f (step %d)",
                                pos.side, pos.symbol, new_sl, steps,
                            )

            # Legacy: simple BE move if partial TP is disabled
            elif not pos.breakeven_moved and not pos.partial_closed:
                be_target = sl_distance * cfg.trailing_breakeven_rr
                if profit_distance >= be_target:
                    new_sl = pos.entry_price
                    ok = modify_sl_tp(pos.symbol, pos.side, sl_price=new_sl)
                    if ok:
                        pos.sl_price = new_sl
                        pos.breakeven_moved = True
                        log.debug(
                            "TRAILING_SL %s: SL moved to BE %.4f (1.0x RR)",
                            pos.symbol, new_sl,
                        )
                        trade_log.info(
                            "TRAILING SL -> BE %s %s | new SL=%.4f",
                            pos.side, pos.symbol, new_sl,
                        )

    def check_position_reeval(self) -> list[FlipRequest]:
        """Re-evaluate losing positions; return FlipRequests for positions to reverse."""
        if not cfg.use_position_flip:
            return []

        now = time.time()
        flips: list[FlipRequest] = []
        session = get_session()

        for pos in list(self._positions.values()):
            held = now - pos.opened_at
            if held < cfg.flip_min_hold_seconds:
                continue

            if pos.flip_count >= cfg.flip_max_per_symbol:
                continue

            if pos.last_flip_time > 0 and (now - pos.last_flip_time) < cfg.flip_cooldown_seconds:
                continue

            try:
                resp = session.get_positions(category=cfg.category, symbol=pos.symbol)
                items = resp["result"]["list"]
                if not items:
                    continue
                mark_price = float(items[0].get("markPrice", 0))
            except Exception as e:
                log.warning("Flip reeval error for %s: %s", pos.symbol, e)
                continue

            if mark_price <= 0 or pos.entry_price <= 0:
                continue

            if pos.side == "Buy":
                pnl_pct = ((mark_price - pos.entry_price) / pos.entry_price) * 100
                pnl_usd = (mark_price - pos.entry_price) * pos.qty
            else:
                pnl_pct = ((pos.entry_price - mark_price) / pos.entry_price) * 100
                pnl_usd = (pos.entry_price - mark_price) * pos.qty

            leveraged_pnl_pct = pnl_pct * cfg.leverage

            if leveraged_pnl_pct >= -cfg.flip_min_loss_pct:
                continue

            log.debug(
                "FLIP_EVAL %s: PnL=%.1f%% ($%.2f), held=%.0fs — checking for reversal",
                pos.symbol, leveraged_pnl_pct, pnl_usd, held,
            )

            sig = generate_signal(pos.symbol)
            if sig is None:
                log.debug("FLIP_EVAL %s: no signal — keeping position", pos.symbol)
                continue

            opposite = (pos.side == "Buy" and sig.side.value == "Sell") or \
                       (pos.side == "Sell" and sig.side.value == "Buy")
            if not opposite:
                log.debug("FLIP_EVAL %s: signal same direction (%s) — keeping", pos.symbol, sig.side.value)
                continue

            if sig.strength < cfg.flip_min_strength:
                log.debug(
                    "FLIP_EVAL %s: signal strength %.2f < %.2f — not strong enough",
                    pos.symbol, sig.strength, cfg.flip_min_strength,
                )
                continue

            log.info(
                "FLIP %s: closing %s (PnL %.1f%% / $%.2f) → opening %s (str=%.2f)",
                pos.symbol, pos.side, leveraged_pnl_pct, pnl_usd, sig.side.value, sig.strength,
            )
            trade_log.info(
                "FLIP %s %s → %s | PnL=%.2f USD (%.1f%%) | held %.0fs | new_str=%.2f",
                pos.symbol, pos.side, sig.side.value,
                pnl_usd, leveraged_pnl_pct, held, sig.strength,
            )

            close_position(pos.symbol, pos.side, pos.qty)
            self._log_close_pnl(pos, mark_price, closed_by="flip")
            self.remove(pos.symbol)

            flips.append(FlipRequest(
                symbol=pos.symbol,
                new_side=sig.side.value,
                signal=sig,
                old_pnl_usd=pnl_usd,
                old_pnl_pct=leveraged_pnl_pct,
            ))

        return flips

    def check_timeouts(self) -> None:
        now = time.time()
        timeout_secs = cfg.position_timeout_hours * 3600

        for pos in list(self._positions.values()):
            elapsed = now - pos.opened_at
            if elapsed >= timeout_secs:
                trade_log.info(
                    "TIMEOUT close %s %s after %.1f hours",
                    pos.side, pos.symbol, elapsed / 3600,
                )
                close_position(pos.symbol, pos.side, pos.qty)
                self._log_close_pnl(pos, pos.entry_price, closed_by="timeout")
                self.remove(pos.symbol)

    def used_margin(self) -> float:
        total = 0.0
        for pos in self._positions.values():
            total += pos.qty * pos.entry_price / cfg.leverage
        return total
