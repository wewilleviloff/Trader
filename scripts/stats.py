"""Quick stats from trades.db"""
import sqlite3
conn = sqlite3.connect('logs/trades.db')
cur = conn.cursor()
cur.execute("""
  SELECT closed_by, COUNT(*), SUM(CASE WHEN pnl_usd > 0 THEN 1 ELSE 0 END), ROUND(SUM(pnl_usd), 2)
  FROM trades WHERE status='closed' AND trend_direction='aggr'
  GROUP BY closed_by
""")
for r in cur.fetchall():
    print(r)
conn.close()
