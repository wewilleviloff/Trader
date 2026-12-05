"""Query trades with big losses in 13-14h period."""
import sqlite3
from datetime import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cur.execute("""
    SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
           entry_time, exit_time, hold_seconds, closed_by, status
    FROM trades
    WHERE status='closed' AND (trend_direction LIKE 'aggr%%' OR trend_direction='')
    AND pnl_usd < 0
    ORDER BY pnl_usd ASC
    LIMIT 30
""")
rows = cur.fetchall()

print("=== BIGGEST LOSSES (by pnl_usd) ===\n")
for r in rows:
    et = datetime.fromtimestamp(r["exit_time"]) if r["exit_time"] else None
    ent = datetime.fromtimestamp(r["entry_time"]) if r["entry_time"] else None
    print(f"id={r['id']} {r['symbol']} {r['side']} | pnl={r['pnl_usd']:.2f} USD | "
          f"exit={et} | closed_by={r['closed_by']}")

# Also: losses in 13:00-14:00 (any timezone - show exit hour)
print("\n=== LOSSES BY EXIT HOUR (UTC) ===\n")
cur.execute("""
    SELECT id, symbol, side, pnl_usd, exit_time, closed_by,
           strftime('%H', datetime(exit_time, 'unixepoch')) as hour_utc
    FROM trades
    WHERE status='closed' AND pnl_usd < 0 AND exit_time > 0
    ORDER BY pnl_usd ASC
    LIMIT 50
""")
for r in cur.fetchall():
    et = datetime.fromtimestamp(r["exit_time"])
    print(f"id={r['id']} {r['symbol']} {r['side']} | pnl={r['pnl_usd']:.2f} | "
          f"exit_utc={et} (hour={r['hour_utc']}) | {r['closed_by']}")
