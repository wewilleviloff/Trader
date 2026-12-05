"""Last 3 losses."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    """SELECT id, symbol, side, entry_price, exit_price, pnl_usd, exit_time
       FROM trades WHERE status='closed' AND pnl_usd < 0
       ORDER BY exit_time DESC LIMIT 3"""
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
for r in rows:
    ex = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    print(f"id={r['id']} {r['symbol']} {r['side']} | PnL={r['pnl_usd']:.2f} | exit={ex}")
