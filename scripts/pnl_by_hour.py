"""PnL by hour (MSK)."""
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
MSK = timezone(timedelta(hours=3))

conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
rows = conn.execute("""
    SELECT entry_time, exit_time, pnl_usd, symbol, side
    FROM trades
    WHERE status='closed' AND trend_direction='aggr'
    ORDER BY entry_time
""").fetchall()
conn.close()

by_hour = defaultdict(lambda: {"pnl": 0, "n": 0, "wins": 0})
for r in rows:
    dt = datetime.fromtimestamp(r["entry_time"], tz=MSK)
    h = dt.strftime("%H:00")
    by_hour[h]["pnl"] += r["pnl_usd"]
    by_hour[h]["n"] += 1
    if r["pnl_usd"] > 0:
        by_hour[h]["wins"] += 1

print("PnL by hour (MSK, entry time):")
print("-" * 50)
for h in sorted(by_hour.keys()):
    d = by_hour[h]
    wr = d["wins"] / d["n"] * 100 if d["n"] else 0
    print(f"  {h}  n={d['n']:3}  WR={wr:.0f}%  PnL=${d['pnl']:+.2f}")

best = max(by_hour.items(), key=lambda x: x[1]["pnl"])
print()
print(f"Best hour: {best[0]} MSK  PnL=${best[1]['pnl']:.2f}  n={best[1]['n']}")
