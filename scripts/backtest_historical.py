"""Historical forward backtest: simulate entries and exits on downloaded klines."""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from bybit_bot.config import cfg
from bybit_bot.indicators import add_all_indicators
from bybit_bot.signal_logic import apply_filters, compute_signal

DATA_DIR = Path("data/klines")
TAKER_FEE_RATE = 0.00055
MAKER_FEE_RATE = 0.0002


@dataclass
class SimPosition:
    symbol: str
    side: str
    entry_price: float
    sl_price: float
    tp_price: float
    atr: float
    entry_ts: float
    qty: float
    notional: float
    fee_usd: float
    breakeven_moved: bool = False
    trail_level: int = 0
    peak_pnl_usd: float = 0.0

    @property
    def min_profit_usd(self) -> float:
        return self.fee_usd * 2


class HistoricalKlineProvider:
    """Load klines from parquet, slice by end_time."""

    def __init__(self, data_dir: Path = DATA_DIR) -> None:
        self.data_dir = data_dir
        self._cache: dict[tuple[str, str], pd.DataFrame] = {}

    def _load(self, symbol: str, interval: str) -> pd.DataFrame:
        key = (symbol, interval)
        if key not in self._cache:
            path = self.data_dir / symbol / f"{interval}.parquet"
            if not path.exists():
                return pd.DataFrame()
            df = pd.read_parquet(path)
            if "timestamp" in df.columns and df["timestamp"].dtype in ("int64", "float64"):
                df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
            self._cache[key] = df
        return self._cache[key]

    def get_klines(
        self,
        symbol: str,
        interval: str,
        end_time_ms: int,
        limit: int = 50,
    ) -> pd.DataFrame:
        """Return candles with timestamp <= end_time_ms, last `limit` rows."""
        df = self._load(symbol, interval)
        if df.empty:
            return df
        if "timestamp" not in df.columns:
            return df
        interval_ms_map = {"1": 60_000, "5": 300_000, "15": 900_000, "60": 3_600_000}
        iv_ms = interval_ms_map.get(interval, 60_000)
        ts_num = pd.to_numeric(df["timestamp"], errors="coerce")
        mask = ts_num + iv_ms <= end_time_ms
        subset = df[mask].tail(limit)
        if subset.empty:
            return subset
        out = subset.copy()
        out["timestamp"] = pd.to_datetime(out["timestamp"].astype("int64"), unit="ms")
        return add_all_indicators(out) if interval == "1" else out


def _check_exit(
    pos: SimPosition,
    high: float,
    low: float,
    close: float,
    ts: float,
) -> tuple[str | None, float]:
    """Return (close_reason, exit_price) or (None, 0)."""
    held_seconds = ts - pos.entry_ts
    held_minutes = held_seconds / 60

    if pos.side == "Buy":
        pnl_usd = (close - pos.entry_price) * pos.qty
        pnl_pct = (close - pos.entry_price) / pos.entry_price * 100
    else:
        pnl_usd = (pos.entry_price - close) * pos.qty
        pnl_pct = (pos.entry_price - close) / pos.entry_price * 100

    tp_dist_usd = abs(pos.tp_price - pos.entry_price) * pos.qty
    if tp_dist_usd <= 0:
        tp_dist_usd = 1e-9

    if pos.side == "Buy" and high >= pos.tp_price:
        return "TP", pos.tp_price
    if pos.side == "Sell" and low <= pos.tp_price:
        return "TP", pos.tp_price

    if pos.side == "Buy" and low <= pos.sl_price:
        return "SL", pos.sl_price
    if pos.side == "Sell" and high >= pos.sl_price:
        return "SL", pos.sl_price

    if held_minutes >= cfg.aggr_max_hold_minutes and pnl_usd >= pos.min_profit_usd:
        return "TIMEOUT", close

    if pnl_usd >= pos.min_profit_usd:
        tp_captured = pnl_usd / tp_dist_usd
        if held_minutes >= cfg.aggr_stale_tier1_minutes and tp_captured >= cfg.aggr_stale_tier1_tp_pct:
            return "STALE_T1", close
        if held_minutes >= cfg.aggr_stale_tier2_minutes and tp_captured >= cfg.aggr_stale_tier2_tp_pct:
            return "STALE_T2", close
        if (
            held_minutes >= cfg.aggr_stale_tier3_minutes
            and pos.trail_level <= 1
            and pnl_pct > cfg.aggr_stale_tier3_min_pnl_pct
        ):
            return "STALE_T3", close

    if cfg.aggr_stall_close_enabled:
        peak = max(pos.peak_pnl_usd, pnl_usd)
        pos.peak_pnl_usd = peak
        if peak > 0 and tp_dist_usd > 0:
            peak_frac = peak / tp_dist_usd
            drawdown = (peak - pnl_usd) / tp_dist_usd
            if peak_frac >= cfg.aggr_stall_min_tp_captured and drawdown >= cfg.aggr_stall_drawdown_pct:
                return "STALL", close

    return None, 0.0


def _update_be_trail(pos: SimPosition, pnl_pct: float, held_minutes: float) -> None:
    """Update SL to BE or progressive trail."""
    if pos.atr <= 0:
        return
    be_threshold_pct = (pos.atr * cfg.aggr_trail_be_atr_mult) / pos.entry_price * 100
    fee_pct = TAKER_FEE_RATE * 2 * 100

    if not pos.breakeven_moved:
        should_be = pnl_pct >= be_threshold_pct or (held_minutes >= cfg.aggr_trail_be_minutes and pnl_pct > fee_pct)
        if should_be:
            fee_buffer = pos.fee_usd / pos.qty if pos.qty > 0 else 0
            safety = pos.entry_price * 0.0001
            fee_buffer += safety
            if pos.side == "Buy":
                pos.sl_price = pos.entry_price + fee_buffer
            else:
                pos.sl_price = pos.entry_price - fee_buffer
            pos.breakeven_moved = True
            pos.trail_level = 1

    if pos.breakeven_moved and pos.atr > 0:
        step_size = pos.atr * cfg.aggr_trail_step_atr_mult
        profit_dist = pnl_pct / 100 * pos.entry_price
        steps_possible = int(profit_dist / step_size) if step_size > 0 else 0
        if steps_possible > pos.trail_level:
            trail_offset = step_size * (steps_possible - 1)
            if pos.side == "Buy":
                pos.sl_price = pos.entry_price + trail_offset
            else:
                pos.sl_price = pos.entry_price - trail_offset
            pos.trail_level = steps_possible


def run(days: int = 30, output_path: str | None = None) -> dict:
    """Run historical backtest. Returns results dict."""
    provider = HistoricalKlineProvider()
    symbols = cfg.aggr_pairs

    all_ts: list[int] = []
    for sym in symbols:
        df = provider._load(sym, "1")
        if df.empty or "timestamp" not in df.columns:
            continue
        ts_num = pd.to_numeric(df["timestamp"], errors="coerce")
        all_ts.extend(ts_num.dropna().astype(int).tolist())
    if not all_ts:
        print("No 1m data. Run: python -m scripts download-klines --days 30")
        return {}

    end_ms = max(all_ts)
    start_ms = min(all_ts)
    # Limit to last N days if requested
    if days > 0:
        cutoff_ms = end_ms - days * 24 * 3600 * 1000
        start_ms = max(start_ms, cutoff_ms)
    interval_ms = 60_000
    timestamps = list(range(int(start_ms), int(end_ms) + 1, interval_ms))
    total_steps = len(timestamps)
    period_days = (end_ms - start_ms) / (1000 * 86400)

    print(f"Backtest: {total_steps:,} minutes ({period_days:.1f} days)")
    print(f"Period: {datetime.fromtimestamp(start_ms/1000):%Y-%m-%d} .. {datetime.fromtimestamp(end_ms/1000):%Y-%m-%d}")
    print("Progress (every 1h sim):")
    sys.stdout.flush()

    trades: list[dict] = []
    positions: dict[str, SimPosition] = {}
    symbol_cooldown: dict[str, float] = {}
    consecutive_losses = 0
    cb_pause_until = 0.0
    progress_interval = 60  # print every 1 hour of sim time

    for i, t in enumerate(timestamps):
        if i > 0 and i % progress_interval == 0:
            pct = 100 * i / total_steps
            dt_str = datetime.fromtimestamp(t / 1000).strftime("%Y-%m-%d %H:%M")
            print(f"  {pct:5.1f}% | {dt_str} | trades={len(trades)} | pos={len(positions)}")
            sys.stdout.flush()

        now_sec = t / 1000.0
        if now_sec < cb_pause_until:
            continue

        for sym, pos in list(positions.items()):
            df_candle = provider._load(sym, "1")
            if df_candle.empty:
                continue
            ts_num = pd.to_numeric(df_candle["timestamp"], errors="coerce")
            entry_ms = int(pos.entry_ts * 1000)
            mask = (ts_num >= entry_ms - interval_ms) & (ts_num + interval_ms <= t)
            rows = df_candle.loc[mask].sort_values("timestamp")
            if rows.empty:
                continue

            exited = False
            for _, row in rows.iterrows():
                high = float(row["high"])
                low = float(row["low"])
                close = float(row["close"])
                ts_val = float(row["timestamp"])
                ts_row = ts_val / 1000

                if pos.side == "Buy":
                    pnl_pct = (close - pos.entry_price) / pos.entry_price * 100
                else:
                    pnl_pct = (pos.entry_price - close) / pos.entry_price * 100
                held_min = (ts_row - pos.entry_ts) / 60

                _update_be_trail(pos, pnl_pct, held_min)

                reason, exit_price = _check_exit(pos, high, low, close, ts_row)
                if reason:
                    if pos.side == "Buy":
                        pnl_usd = (exit_price - pos.entry_price) * pos.qty
                    else:
                        pnl_usd = (pos.entry_price - exit_price) * pos.qty
                    pnl_usd -= pos.fee_usd
                    pnl_pct = pnl_usd / pos.notional * 100 if pos.notional > 0 else 0

                    trades.append({
                        "symbol": sym,
                        "side": pos.side,
                        "entry_price": pos.entry_price,
                        "exit_price": exit_price,
                        "pnl_usd": pnl_usd,
                        "pnl_pct": pnl_pct,
                        "hold_seconds": (ts_row - pos.entry_ts),
                        "closed_by": f"aggr_{reason}",
                    })
                    del positions[sym]
                    if reason == "SL" and pnl_usd < 0:
                        symbol_cooldown[sym] = now_sec + cfg.aggr_symbol_cooldown_sec
                        consecutive_losses += 1
                        if consecutive_losses >= cfg.aggr_max_consecutive_losses:
                            cb_pause_until = now_sec + cfg.aggr_consecutive_loss_pause_sec
                    elif pnl_usd >= 0:
                        consecutive_losses = 0
                    exited = True
                    break
            if exited:
                continue

        if len(positions) < cfg.aggr_max_positions:
            for symbol in symbols:
                if symbol in positions:
                    continue
                if symbol in symbol_cooldown and now_sec < symbol_cooldown[symbol]:
                    continue

                df_1m = provider.get_klines(symbol, "1", t, 50)
                df_5m = provider.get_klines(symbol, "5", t, 50)
                df_15m = provider.get_klines(symbol, "15", t, 50)
                df_1h = provider.get_klines(symbol, "60", t, 25)

                if df_1m.empty or len(df_1m) < 30:
                    continue

                signal = compute_signal(df_1m, df_5m, df_15m, df_1h, symbol, now_sec)
                if signal is None:
                    continue

                ok, reason = apply_filters(signal, df_1m, df_5m, df_15m, df_1h, symbol, now_sec)
                if not ok:
                    continue

                same_dir = sum(1 for p in positions.values() if p.side == signal["side"])
                limit = cfg.aggr_max_same_direction_buy if signal["side"] == "Buy" else cfg.aggr_max_same_direction_sell
                if same_dir >= limit:
                    continue

                entry = float(signal["entry_price"])
                qty = cfg.aggr_position_usd * cfg.aggr_leverage / entry
                notional = qty * entry
                fee_usd = notional * (TAKER_FEE_RATE + MAKER_FEE_RATE)

                positions[symbol] = SimPosition(
                    symbol=symbol,
                    side=signal["side"],
                    entry_price=entry,
                    sl_price=float(signal["sl_price"]),
                    tp_price=float(signal["tp_price"]),
                    atr=float(signal.get("atr", 0) or 0),
                    entry_ts=now_sec,
                    qty=qty,
                    notional=notional,
                    fee_usd=fee_usd,
                )

    wins = sum(1 for tr in trades if tr["pnl_usd"] > 0)
    losses = sum(1 for tr in trades if tr["pnl_usd"] < 0)
    total_pnl = sum(tr["pnl_usd"] for tr in trades)
    gross_profit = sum(tr["pnl_usd"] for tr in trades if tr["pnl_usd"] > 0)
    gross_loss = sum(tr["pnl_usd"] for tr in trades if tr["pnl_usd"] < 0)
    avg_hold = sum(tr["hold_seconds"] for tr in trades) / len(trades) / 60 if trades else 0

    by_symbol: dict[str, dict] = defaultdict(lambda: {"trades": 0, "wins": 0, "losses": 0, "pnl": 0.0})
    for tr in trades:
        by_symbol[tr["symbol"]]["trades"] += 1
        if tr["pnl_usd"] > 0:
            by_symbol[tr["symbol"]]["wins"] += 1
        else:
            by_symbol[tr["symbol"]]["losses"] += 1
        by_symbol[tr["symbol"]]["pnl"] += tr["pnl_usd"]

    results = {
        "total": len(trades),
        "wins": wins,
        "losses": losses,
        "win_rate": wins / len(trades) * 100 if trades else 0,
        "total_pnl": round(total_pnl, 2),
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "avg_hold_min": round(avg_hold, 1),
        "by_symbol": dict(by_symbol),
    }

    print("=" * 70)
    print("HISTORICAL BACKTEST")
    print("=" * 70)
    print(f"Period: {days} days | Trades: {len(trades)}")
    print(f"Wins: {wins} | Losses: {losses} | WR: {results['win_rate']:.1f}%")
    print(f"Net PnL: ${total_pnl:.2f} | Gross +${gross_profit:.2f} / ${gross_loss:.2f}")
    print(f"Avg Hold: {avg_hold:.1f} min")
    print("\nBy symbol:")
    for sym, data in sorted(by_symbol.items()):
        wr = data["wins"] / data["trades"] * 100 if data["trades"] > 0 else 0
        print(f"  {sym}: n={data['trades']} WR={wr:.0f}% PnL=${data['pnl']:.2f}")
    print("=" * 70)

    if output_path:
        with open(output_path, "w") as f:
            json.dump({"trades": trades, "summary": results}, f, indent=2)
        print(f"Results saved to {output_path}")

    return results


def main() -> None:
    import argparse
    p = argparse.ArgumentParser(description="Historical backtest on downloaded klines")
    p.add_argument("--days", type=int, default=30, help="Days of data to use")
    p.add_argument("--output", "-o", type=str, help="Output JSON path")
    args = p.parse_args()
    run(days=args.days, output_path=args.output)


if __name__ == "__main__":
    main()
