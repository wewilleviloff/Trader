import sqlite3
import sys
sys.path.insert(0, ".")
conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT * FROM trades WHERE symbol='HYPEUSDT' AND pnl_usd < 0 AND status='closed' ORDER BY entry_time"
)
rows = cur.fetchall()
conn.close()
import datetime
tz = datetime.timezone.utc
for r in rows:
    d = dict(r)
    if "entry_time" in d and d["entry_time"]:
        d["entry_local"] = datetime.datetime.fromtimestamp(d["entry_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    if "exit_time" in d and d["exit_time"]:
        d["exit_local"] = datetime.datetime.fromtimestamp(d["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    print(d)
