import sqlite3
import time

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row

rows = conn.execute(
    """SELECT symbol, side, pnl_usd, pnl_pct, hold_seconds, closed_by,
              signal_strength, rsi_at_entry, entry_time, exit_time
       FROM trades WHERE status='closed' AND trend_direction='aggr'
       ORDER BY exit_time ASC"""
).fetchall()

print(f"=== TOTAL: {len(rows)} trades ===")
wins = [r for r in rows if r["pnl_usd"] >= 0]
losses = [r for r in rows if r["pnl_usd"] < 0]
wr = len(wins) / len(rows) * 100 if rows else 0
print(f"Wins: {len(wins)}, Losses: {len(losses)}, WR: {wr:.1f}%")
print(f"Gross profit: ${sum(r['pnl_usd'] for r in wins):.2f}")
print(f"Gross loss: ${sum(r['pnl_usd'] for r in losses):.2f}")
print(f"Net: ${sum(r['pnl_usd'] for r in rows):.2f}")
if wins:
    print(f"Avg win: ${sum(r['pnl_usd'] for r in wins)/len(wins):.4f}")
    print(f"Avg hold win: {sum(r['hold_seconds'] for r in wins)/len(wins)/60:.1f}m")
if losses:
    print(f"Avg loss: ${sum(r['pnl_usd'] for r in losses)/len(losses):.4f}")
    print(f"Avg hold loss: {sum(r['hold_seconds'] for r in losses)/len(losses)/60:.1f}m")
print()

print("=== BY CLOSED_BY ===")
cb_names = set(r["closed_by"] for r in rows)
for cb_name in sorted(cb_names):
    cb_rows = [r for r in rows if r["closed_by"] == cb_name]
    cb_wins = [r for r in cb_rows if r["pnl_usd"] >= 0]
    cb_wr = len(cb_wins) / len(cb_rows) * 100
    pnl = sum(r["pnl_usd"] for r in cb_rows)
    avg = pnl / len(cb_rows)
    print(f"  {cb_name:20s}: n={len(cb_rows):3d}  WR={cb_wr:5.1f}%  PnL=${pnl:+8.2f}  avg=${avg:+.4f}")
print()

print("=== BY SYMBOL ===")
for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]:
    s_rows = [r for r in rows if r["symbol"] == sym]
    if not s_rows:
        continue
    s_wins = [r for r in s_rows if r["pnl_usd"] >= 0]
    s_wr = len(s_wins) / len(s_rows) * 100
    pnl = sum(r["pnl_usd"] for r in s_rows)
    print(f"  {sym:12s}: n={len(s_rows):3d}  WR={s_wr:5.1f}%  PnL=${pnl:+8.2f}  avg=${pnl/len(s_rows):+.4f}")
print()

print("=== BY SIDE ===")
for side in ["Buy", "Sell"]:
    s_rows = [r for r in rows if r["side"] == side]
    if not s_rows:
        continue
    s_wins = [r for r in s_rows if r["pnl_usd"] >= 0]
    s_wr = len(s_wins) / len(s_rows) * 100
    pnl = sum(r["pnl_usd"] for r in s_rows)
    print(f"  {side:6s}: n={len(s_rows):3d}  WR={s_wr:5.1f}%  PnL=${pnl:+8.2f}  avg=${pnl/len(s_rows):+.4f}")
print()

print("=== BY SCORE BRACKET ===")
for lo, hi in [(60, 70), (70, 80), (80, 90), (90, 100), (100, 200)]:
    s_rows = [r for r in rows if lo <= r["signal_strength"] * 100 < hi]
    if not s_rows:
        continue
    s_wins = [r for r in s_rows if r["pnl_usd"] >= 0]
    s_wr = len(s_wins) / len(s_rows) * 100
    pnl = sum(r["pnl_usd"] for r in s_rows)
    print(f"  score {lo:3d}-{hi:3d}: n={len(s_rows):3d}  WR={s_wr:5.1f}%  PnL=${pnl:+8.2f}")
print()

print("=== FIRST 50 vs LAST 50 ===")
first50 = rows[:50]
last50 = rows[-50:]
for label, subset in [("First 50", first50), ("Last 50", last50)]:
    w = [r for r in subset if r["pnl_usd"] >= 0]
    l = [r for r in subset if r["pnl_usd"] < 0]
    s_wr = len(w) / len(subset) * 100
    pnl = sum(r["pnl_usd"] for r in subset)
    avg_w = sum(r["pnl_usd"] for r in w) / len(w) if w else 0
    avg_l = sum(r["pnl_usd"] for r in l) / len(l) if l else 0
    print(f"  {label:10s}: WR={s_wr:5.1f}%  PnL=${pnl:+.2f}  avg_win=${avg_w:.4f}  avg_loss=${avg_l:.4f}")
print()

print("=== AVG PNL BY HOLD TIME ===")
for lo_m, hi_m in [(0, 2), (2, 5), (5, 10), (10, 15), (15, 30), (30, 999)]:
    h_rows = [r for r in rows if lo_m * 60 <= r["hold_seconds"] < hi_m * 60]
    if not h_rows:
        continue
    h_wins = [r for r in h_rows if r["pnl_usd"] >= 0]
    h_wr = len(h_wins) / len(h_rows) * 100
    pnl = sum(r["pnl_usd"] for r in h_rows)
    print(f"  {lo_m:2d}-{hi_m:3d}m: n={len(h_rows):3d}  WR={h_wr:5.1f}%  PnL=${pnl:+.2f}  avg=${pnl/len(h_rows):+.4f}")
print()

print("=== LAST 20 TRADES ===")
for r in rows[-20:]:
    t = time.strftime("%H:%M", time.localtime(r["exit_time"]))
    score = r["signal_strength"] * 100
    hold_m = r["hold_seconds"] / 60
    print(
        f"  {t} {r['symbol']:10s} {r['side']:4s} score={score:3.0f}  "
        f"PnL=${r['pnl_usd']:+.4f}  hold={hold_m:5.1f}m  closed_by={r['closed_by']}"
    )

conn.close()
