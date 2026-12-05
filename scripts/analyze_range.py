"""Analyze trades in a time range. Usage: python -m scripts.analyze_range [--start 15:00] [--end 17:50] [--date 2026-03-04]"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
TAKER_FEE_RATE = 0.00055


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="15:00", help="Start time HH:MM")
    parser.add_argument("--end", default="17:50", help="End time HH:MM")
    parser.add_argument("--date", default="2026-03-04", help="Date YYYY-MM-DD")
    parser.add_argument("--detail", action="store_true", help="Show short losses + BTC/DOT with full params")
    args = parser.parse_args()

    def parse_time(s: str) -> tuple[int, int]:
        h, m = map(int, s.split(":"))
        return h, m

    sh, sm = parse_time(args.start)
    eh, em = parse_time(args.end)
    y, mo, d = map(int, args.date.split("-"))

    dt_start = datetime(y, mo, d, sh, sm, 0)
    dt_end = datetime(y, mo, d, eh, em, 0)
    ts_start = dt_start.timestamp()
    ts_end = dt_end.timestamp()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
             AND exit_time >= ? AND exit_time <= ?
           ORDER BY exit_time ASC""",
        (ts_start, ts_end),
    ).fetchall()
    conn.close()

    if not rows:
        print(f"No trades found in {args.date} {args.start} - {args.end}")
        return

    wins = [r for r in rows if r["pnl_usd"] > 0]
    losses = [r for r in rows if r["pnl_usd"] <= 0]
    total_pnl = sum(r["pnl_usd"] for r in rows)
    total_notional = sum(r["entry_price"] * r["qty"] for r in rows)
    # pnl_usd from Bybit closedPnl — already net (fees included)

    print("=" * 60)
    print(f"ANALYSIS: {args.date} {args.start} - {args.end}")
    print("=" * 60)
    print()
    print(f"Total trades: {len(rows)}")
    print(f"Wins: {len(wins)} | Losses: {len(losses)}")
    print(f"Win Rate: {len(wins) / len(rows) * 100:.1f}%")
    print()
    print(f"PnL: ${total_pnl:.2f} (net, fees included)")
    print()

    by_symbol: dict[str, list] = {}
    for r in rows:
        by_symbol.setdefault(r["symbol"], []).append(r)

    print("By symbol:")
    for sym in sorted(by_symbol.keys()):
        sub = by_symbol[sym]
        pnl = sum(r["pnl_usd"] for r in sub)
        wr = sum(1 for r in sub if r["pnl_usd"] > 0) / len(sub) * 100
        print(f"  {sym}: n={len(sub)} WR={wr:.0f}% PnL=${pnl:.2f}")

    print()
    print("By closed_by:")
    by_reason: dict[str, list] = {}
    for r in rows:
        by_reason.setdefault(r["closed_by"] or "?", []).append(r)
    for reason in sorted(by_reason.keys()):
        sub = by_reason[reason]
        pnl = sum(r["pnl_usd"] for r in sub)
        print(f"  {reason}: n={len(sub)} PnL=${pnl:.2f}")

    print()
    print("Trades (last 20):")
    print("-" * 80)
    for r in rows[-20:]:
        et = datetime.fromtimestamp(r["entry_time"]).strftime("%H:%M") if r["entry_time"] else "?"
        xt = datetime.fromtimestamp(r["exit_time"]).strftime("%H:%M") if r["exit_time"] else "?"
        held = r["hold_seconds"] / 60 if r["hold_seconds"] else 0
        print(f"  {r['symbol']:12} {r['side']:4} {et}-{xt} held={held:.1f}m PnL=${r['pnl_usd']:+.2f} {r['closed_by'] or ''}")

    if args.detail:
        _print_detail(rows)
    print("=" * 60)


def _print_detail(rows: list) -> None:
    """Point 2: short losses (hold 12-30 sec). Point 5: BTCUSDT, DOTUSDT losses."""
    held_sec = lambda r: r["hold_seconds"] or 0
    short_losses = [r for r in rows if r["pnl_usd"] < 0 and 12 <= held_sec(r) <= 30]
    btc_dot = [r for r in rows if r["symbol"] in ("BTCUSDT", "DOTUSDT") and r["pnl_usd"] < 0]
    # Merge, dedupe by id
    seen = set()
    detail_rows = []
    for r in short_losses + btc_dot:
        if r["id"] not in seen:
            seen.add(r["id"])
            detail_rows.append(r)

    if not detail_rows:
        return
    print()
    print("=" * 70)
    print("DETAIL: Short losses (hold 12-30s) + BTCUSDT/DOTUSDT losses")
    print("=" * 70)
    for r in sorted(detail_rows, key=lambda x: x["exit_time"]):
        held = held_sec(r) / 60
        et = datetime.fromtimestamp(r["entry_time"]).strftime("%H:%M:%S") if r["entry_time"] else "?"
        xt = datetime.fromtimestamp(r["exit_time"]).strftime("%H:%M:%S") if r["exit_time"] else "?"
        score = r["signal_strength"] * 100 if r["signal_strength"] else 0
        rsi = r["rsi_at_entry"] or 0
        atr = r["atr_at_entry"] or 0
        notional = r["entry_price"] * r["qty"]
        sl_pct = abs(r["exit_price"] - r["entry_price"]) / r["entry_price"] * 100
        print()
        print(f"  {r['symbol']} {r['side']} | entry {et} -> exit {xt} | held {held:.2f}m | PnL ${r['pnl_usd']:.2f}")
        print(f"  closed_by: {r['closed_by']}")
        print(f"  entry_price: {r['entry_price']:.4f} | exit_price: {r['exit_price']:.4f} | qty: {r['qty']}")
        print(f"  notional: ${notional:.2f} | move_to_exit: {sl_pct:.2f}%")
        print(f"  score: {score:.0f} | RSI: {rsi:.1f} | ATR: {atr:.4f}")


if __name__ == "__main__":
    main()
