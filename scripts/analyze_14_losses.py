"""Analyze 14 losses - aggr strategy."""
import sqlite3
import datetime
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "logs" / "trades.db"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
       entry_time, exit_time, hold_seconds, closed_by, signal_strength, rsi_at_entry, trend_direction
       FROM trades
       WHERE status='closed' AND pnl_usd < 0
       AND (trend_direction LIKE 'aggr%' OR trend_direction IS NULL OR trend_direction = '')
       ORDER BY exit_time DESC
       LIMIT 14"""
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
print("=" * 80)
print("14 ПОСЛЕДНИХ УБЫТКОВ (aggr + legacy)")
print("=" * 80)

by_symbol = {}
by_side = {}
total_pnl = 0

for r in rows:
    d = dict(r)
    ex = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M")
    by_symbol[r["symbol"]] = by_symbol.get(r["symbol"], 0) + 1
    by_side[r["side"]] = by_side.get(r["side"], 0) + 1
    total_pnl += r["pnl_usd"]
    score = r["signal_strength"] if r["signal_strength"] is not None else 0
    rsi = r["rsi_at_entry"] if r["rsi_at_entry"] is not None else 0
    score_str = f"{score:.0f}" if isinstance(score, (int, float)) else str(score)
    hold_m = r["hold_seconds"] / 60 if r["hold_seconds"] else 0
    print(f"id={r['id']:3} {r['symbol']:12} {r['side']:4} | PnL={r['pnl_usd']:7.2f} | "
          f"hold={hold_m:.1f}m | score={score_str} RSI={rsi:.1f} | {ex} {r['closed_by']}")

print()
print("По символам:", dict(sorted(by_symbol.items(), key=lambda x: -x[1])))
print("По стороне:", by_side)
print("Суммарный убыток: $%.2f" % total_pnl)
print()
print("Закрыто по exchange_sl_tp (SL биржи):", sum(1 for r in rows if r["closed_by"] == "exchange_sl_tp"))
print("Закрыто по aggr_SL (бот):", sum(1 for r in rows if r["closed_by"] == "aggr_SL"))
