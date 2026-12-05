"""Quick PnL calc. Uses same filter as dashboard: trend_direction LIKE 'aggr%'."""
import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
conn = sqlite3.connect(db)
cur = conn.cursor()

# Dashboard uses get_stats(trend_filter="aggr") -> trend_direction LIKE 'aggr%'
trend_sql = "trend_direction LIKE 'aggr%'"

cur.execute(f"""
    SELECT COUNT(*), SUM(pnl_usd),
    SUM(CASE WHEN pnl_usd > 0 THEN 1 ELSE 0 END),
    SUM(CASE WHEN pnl_usd < 0 THEN 1 ELSE 0 END)
    FROM trades
    WHERE status='closed' AND {trend_sql} AND symbol != 'HYPEUSDT'
""", ())
row = cur.fetchone()
pnl = row[1] if row[1] is not None else 0
print("Без HYPEUSDT (filter: aggr%):")
print(f"  Сделок: {row[0]}")
print(f"  PnL: ${pnl:.2f}")
print(f"  Wins: {row[2]} | Losses: {row[3]}")

cur.execute(f"""
    SELECT COUNT(*), SUM(pnl_usd) FROM trades
    WHERE status='closed' AND {trend_sql}
""", ())
r2 = cur.fetchone()
pnl2 = r2[1] if r2[1] is not None else 0
print()
print("С HYPEUSDT (как на дашборде):")
print(f"  Сделок: {r2[0]} | PnL: ${pnl2:.2f}")

# Debug: compare filters
cur.execute("SELECT trend_direction, COUNT(*), SUM(pnl_usd) FROM trades WHERE status='closed' GROUP BY trend_direction")
print()
print("По trend_direction:")
for r in cur.fetchall():
    print(f"  {r[0] or '(empty)'}: {r[1]} trades, ${r[2] or 0:.2f}")

conn.close()
