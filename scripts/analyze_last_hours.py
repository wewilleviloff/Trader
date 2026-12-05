"""Analyze trades in last N hours. Usage: python -m scripts.analyze_last_hours [--hours 4]"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "logs" / "trades.db"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=4, help="Hours to look back")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    now = datetime.now(timezone.utc).timestamp()
    start = now - args.hours * 3600

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry, entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
             AND exit_time >= ? AND exit_time <= ?
           ORDER BY exit_time ASC""",
        (start, now),
    ).fetchall()
    conn.close()

    if not rows:
        start_dt = datetime.fromtimestamp(start)
        end_dt = datetime.fromtimestamp(now)
        print(f"No trades in last {args.hours} hours ({start_dt:%Y-%m-%d %H:%M} - {end_dt:%Y-%m-%d %H:%M} UTC)")
        return

    wins = [r for r in rows if r["pnl_usd"] > 0]
    losses = [r for r in rows if r["pnl_usd"] <= 0]
    total_pnl = sum(r["pnl_usd"] for r in rows)
    wr = len(wins) / len(rows) * 100

    start_dt = datetime.fromtimestamp(start)
    end_dt = datetime.fromtimestamp(now)
    print("=" * 65)
    print(f"ANALYSIS: Last {args.hours} hours ({start_dt:%Y-%m-%d %H:%M} - {end_dt:%Y-%m-%d %H:%M} UTC)")
    print("=" * 65)
    print()
    print(f"Total trades: {len(rows)}")
    print(f"Wins: {len(wins)} | Losses: {len(losses)}")
    print(f"Win Rate: {wr:.1f}%")
    print()
    print(f"PnL: ${total_pnl:.2f} (net, fees included)")
    print()

    by_sym: dict[str, list] = {}
    for r in rows:
        by_sym.setdefault(r["symbol"], []).append(r)
    print("By symbol:")
    for sym in sorted(by_sym.keys()):
        sub = by_sym[sym]
        pnl = sum(r["pnl_usd"] for r in sub)
        swr = sum(1 for r in sub if r["pnl_usd"] > 0) / len(sub) * 100
        print(f"  {sym}: n={len(sub)} WR={swr:.0f}% PnL=${pnl:.2f}")

    print()
    by_reason: dict[str, list] = {}
    for r in rows:
        by_reason.setdefault(r["closed_by"] or "?", []).append(r)
    print("By closed_by:")
    for reason in sorted(by_reason.keys()):
        sub = by_reason[reason]
        pnl = sum(r["pnl_usd"] for r in sub)
        print(f"  {reason}: n={len(sub)} PnL=${pnl:.2f}")

    print()
    print("All trades:")
    print("-" * 85)
    for r in rows:
        et = datetime.fromtimestamp(r["entry_time"]).strftime("%H:%M") if r["entry_time"] else "?"
        xt = datetime.fromtimestamp(r["exit_time"]).strftime("%H:%M") if r["exit_time"] else "?"
        held = r["hold_seconds"] / 60 if r["hold_seconds"] else 0
        print(f"  {r['symbol']:12} {r['side']:4} {et}-{xt} held={held:.1f}m PnL=${r['pnl_usd']:+.2f} {r['closed_by'] or ''}")
    print("=" * 65)


if __name__ == "__main__":
    main()
