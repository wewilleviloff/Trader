"""Quick analysis of current trades in DB."""
import sqlite3

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM trades")
total = cur.fetchone()[0]
print(f"Total trades: {total}")
if total == 0:
    print("No trades to analyze")
    raise SystemExit

cur.execute("""
    SELECT symbol, side, signal_strength, entry_price, exit_price,
           closed_by, pnl_usd, pnl_pct, hold_seconds, trend_direction,
           rsi_at_entry, atr_at_entry, entry_time, exit_time
    FROM trades ORDER BY entry_time
""")
rows = cur.fetchall()
wins = [r for r in rows if r["pnl_usd"] > 0]
losses = [r for r in rows if r["pnl_usd"] <= 0]
total_pnl = sum(r["pnl_usd"] for r in rows)
avg_hold = sum(r["hold_seconds"] for r in rows) / len(rows) / 60 if rows else 0

print(f"\nWins: {len(wins)}, Losses: {len(losses)}")
print(f"Win rate: {len(wins)/len(rows)*100:.0f}%")
print(f"Total PnL: ${total_pnl:.2f}")
print(f"Avg hold: {avg_hold:.1f} min\n")

print("=" * 110)
print("WINNING TRADES")
print("=" * 110)
for r in wins:
    hold_m = r["hold_seconds"] / 60
    print(
        f'{r["symbol"]:12s} {r["side"]:4s} score={int(r["signal_strength"]):3d} '
        f'closed={r["closed_by"]:10s} PnL=${r["pnl_usd"]:+.4f} ({r["pnl_pct"]:+.2f}%) '
        f"hold={hold_m:.1f}m  trend={r['trend_direction']}"
    )

print("\n" + "=" * 110)
print("LOSING TRADES (detailed)")
print("=" * 110)
for r in losses:
    hold_m = r["hold_seconds"] / 60
    print(
        f'{r["symbol"]:12s} {r["side"]:4s} score={int(r["signal_strength"]):3d} '
        f'closed={r["closed_by"]:10s} PnL=${r["pnl_usd"]:+.4f} ({r["pnl_pct"]:+.2f}%) '
        f"hold={hold_m:.1f}m"
    )
    print(
        f"  entry={r['entry_price']:.4f}  exit={r['exit_price']:.4f}  "
        f"trend={r['trend_direction']}  RSI={r['rsi_at_entry']:.1f}  ATR={r['atr_at_entry']:.6f}"
    )
    print()

# Summary by closed_by
print("=" * 110)
print("CLOSE REASONS BREAKDOWN")
print("=" * 110)
reasons = {}
for r in rows:
    cb = r["closed_by"]
    if cb not in reasons:
        reasons[cb] = {"count": 0, "pnl": 0.0}
    reasons[cb]["count"] += 1
    reasons[cb]["pnl"] += r["pnl_usd"]
for reason, data in sorted(reasons.items(), key=lambda x: -x[1]["count"]):
    print(f"  {reason:12s}  count={data['count']:2d}  PnL=${data['pnl']:.2f}")

conn.close()
