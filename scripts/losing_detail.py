"""Extract trend indicators from logs for losing trades."""
import sqlite3
import datetime
import re

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT symbol, side, signal_strength, entry_price, exit_price, "
    "pnl_usd, pnl_pct, hold_seconds, entry_time, closed_by, rsi_at_entry "
    "FROM trades WHERE pnl_usd <= 0 ORDER BY entry_time"
)
rows = cur.fetchall()
conn.close()

log_lines = []
try:
    with open("logs/bot.log", "r", encoding="utf-8", errors="replace") as f:
        log_lines = f.readlines()
except FileNotFoundError:
    pass

for r in rows:
    ts = datetime.datetime.fromtimestamp(r["entry_time"]).strftime("%H:%M:%S")
    hold_m = r["hold_seconds"] / 60
    sym = r["symbol"]
    side_str = "Buy" if r["side"] == "Buy" else "Sell"

    print(f"\n{'='*90}")
    print(
        f"{ts}  {sym:12s} {r['side']:4s}  score={int(r['signal_strength']):3d}  "
        f"RSI={r['rsi_at_entry']:.1f}  PnL={r['pnl_pct']:+.2f}%  "
        f"hold={hold_m:.1f}m  closed={r['closed_by']}"
    )
    print(f"  entry={r['entry_price']:.4f}  exit={r['exit_price']:.4f}")

    # Find SIGNAL log line near this entry
    entry_hms = ts
    for line in log_lines:
        if f"AGGR SIGNAL {side_str} {sym}" in line and entry_hms[:5] in line:
            # Extract score, 5M, 15M, 1H info
            print(f"  LOG: {line.strip()}")
            break
    # Find trend info
    for line in log_lines:
        if f"AGGR {sym}: score=" in line and entry_hms[:5] in line:
            print(f"  SCORE: {line.strip()}")
            break

print()
