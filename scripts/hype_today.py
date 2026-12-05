"""All HYPEUSDT trades today (local date)."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT * FROM trades WHERE symbol='HYPEUSDT' ORDER BY entry_time"
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
today = datetime.datetime.now().astimezone().date()
for r in rows:
    et = r["entry_time"]
    local = datetime.datetime.fromtimestamp(et, tz=tz).astimezone()
    if local.date() != today:
        continue
    ex = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%H:%M:%S") if r["exit_time"] else "-"
    pnl = r["pnl_usd"]
    sign = "+" if pnl >= 0 else ""
    print(f"id={r['id']} side={r['side']} pnl={sign}{pnl:.2f} entry={local.strftime('%H:%M:%S')} exit={ex} closed_by={r['closed_by']}")
