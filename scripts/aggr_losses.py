"""Show losses with trend_direction='aggr' (current strategy)."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, entry_time, exit_time,
       hold_seconds, closed_by, trend_direction FROM trades
       WHERE status='closed' AND trend_direction='aggr' AND pnl_usd < 0
       ORDER BY exit_time"""
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
for r in rows:
    d = dict(r)
    d["entry_local"] = datetime.datetime.fromtimestamp(d["entry_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    d["exit_local"] = datetime.datetime.fromtimestamp(d["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    for k in ("entry_time", "exit_time"):
        d.pop(k, None)
    print(d)
