"""Trades 20:00-21:00 (local)."""
import sqlite3
import datetime
conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute("SELECT * FROM trades WHERE status='closed' ORDER BY entry_time")
rows = cur.fetchall()
conn.close()
tz = datetime.timezone.utc
for r in rows:
    et = r["entry_time"]
    local = datetime.datetime.fromtimestamp(et, tz=tz).astimezone()
    if local.hour == 20:
        d = dict(r)
        d["entry_local"] = local.strftime("%Y-%m-%d %H:%M:%S")
        d["exit_local"] = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        d["hold_sec"] = round(r["hold_seconds"], 1) if r["hold_seconds"] else None
        print(d)
