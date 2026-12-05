"""All HYPEUSDT trades."""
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
for r in rows:
    d = dict(r)
    if r["entry_time"]:
        d["entry_local"] = datetime.datetime.fromtimestamp(r["entry_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    if r["exit_time"]:
        d["exit_local"] = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    # Keep only relevant fields for display
    keep = ["id", "side", "entry_price", "exit_price", "qty", "pnl_usd", "entry_local", "exit_local", "hold_seconds", "closed_by", "status", "signal_strength"]
    out = {k: d.get(k) for k in keep if k in d}
    print(out)
