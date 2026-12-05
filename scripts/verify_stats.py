"""Verify Trade Stats: 6 losses, 28 wins (aggr filter)."""
import sqlite3
import datetime

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    """SELECT id, symbol, side, entry_price, exit_price, pnl_usd, entry_time, exit_time, 
       hold_seconds, closed_by, trend_direction FROM trades
       WHERE status='closed' AND (trend_direction LIKE 'aggr%' OR trend_direction IS NULL OR trend_direction = '')
       ORDER BY exit_time ASC"""
)
rows = cur.fetchall()
conn.close()

tz = datetime.timezone.utc
wins = [r for r in rows if r["pnl_usd"] >= 0]
losses = [r for r in rows if r["pnl_usd"] < 0]

print("=" * 60)
print("LOSSES (%d):" % len(losses))
print("=" * 60)
for r in losses:
    et = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M")
    print("id=%d %s %s | entry=%.4f exit=%.4f | PnL=%.2f | %s" % (
        r["id"], r["symbol"], r["side"], r["entry_price"], r["exit_price"], 
        r["pnl_usd"], et))

print()
print("=" * 60)
print("WINS (%d):" % len(wins))
print("=" * 60)
for r in wins:
    et = datetime.datetime.fromtimestamp(r["exit_time"], tz=tz).astimezone().strftime("%Y-%m-%d %H:%M")
    print("id=%d %s %s | entry=%.4f exit=%.4f | PnL=+.2f | %s" % (
        r["id"], r["symbol"], r["side"], r["entry_price"], r["exit_price"], 
        r["pnl_usd"], et) if r["pnl_usd"] >= 0 else "")

print()
print("TOTAL: %d wins, %d losses, sum_pnl=%.2f" % (
    len(wins), len(losses), sum(r["pnl_usd"] for r in rows)))
