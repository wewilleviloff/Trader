"""Trades between 19:00-20:00 (local)."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute("SELECT * FROM trades ORDER BY entry_time")
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
for r in rows:
    et = r["entry_time"]
    if not et:
        continue
    local = datetime.datetime.fromtimestamp(et, tz=tz).astimezone()
    if local.hour != 19:
        continue
    d = dict(r)
    d["entry_local"] = local.strftime("%Y-%m-%d %H:%M:%S")
    d["exit_local"] = (
        datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        if r["exit_time"] else None
    )
    d["hold_sec"] = round(r["hold_seconds"], 1) if r["hold_seconds"] else None
    d["pnl"] = round(r["pnl_usd"], 2) if r.get("pnl_usd") is not None else None
    print(d)
