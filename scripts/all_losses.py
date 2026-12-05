"""Show all 6 losses."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT * FROM trades WHERE status='closed' AND pnl_usd < 0 ORDER BY entry_time"
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
for r in rows:
    d = dict(r)
    if r["entry_time"]:
        d["entry_local"] = datetime.datetime.fromtimestamp(r["entry_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    if r["exit_time"]:
        d["exit_local"] = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    d["hold_sec"] = round(r["hold_seconds"], 1) if r["hold_seconds"] else None
    print(d)
