"""Buy entries by RSI zone."""
import sqlite3
from collections import defaultdict

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute("""
    SELECT side, pnl_usd, rsi_at_entry
    FROM trades
    WHERE status='closed' AND (trend_direction LIKE 'aggr%%' OR trend_direction='')
    AND side='Buy' AND rsi_at_entry IS NOT NULL AND rsi_at_entry > 0
    ORDER BY exit_time
""")
rows = cur.fetchall()

zones = [
    (0, 30, "0-30 oversold"),
    (30, 40, "30-40"),
    (40, 50, "40-50 neutral"),
    (50, 60, "50-60"),
    (60, 70, "60-70"),
    (70, 100, "70+ overbought"),
]
by_zone = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": 0, "rsis": []})

for r in rows:
    rsi = r["rsi_at_entry"]
    pnl = r["pnl_usd"]
    for lo, hi, name in zones:
        if lo <= rsi < hi:
            by_zone[name]["rsis"].append(rsi)
            by_zone[name]["pnl"] += pnl
            if pnl >= 0:
                by_zone[name]["wins"] += 1
            else:
                by_zone[name]["losses"] += 1
            break

print("Buy entries by RSI zone (aggr trades):")
print("-" * 65)
for _, _, name in zones:
    d = by_zone[name]
    n = d["wins"] + d["losses"]
    if n == 0:
        continue
    wr = 100 * d["wins"] / n
    rsis = d["rsis"]
    avg_rsi = sum(rsis) / len(rsis) if rsis else 0
    print(f"{name:18} | n={n:3} | W:{d['wins']} L:{d['losses']} | WR={wr:.0f}% | PnL=${d['pnl']:+.2f} | avg RSI={avg_rsi:.1f}")

conn.close()
