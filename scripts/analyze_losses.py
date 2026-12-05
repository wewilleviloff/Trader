"""
Deep analysis of losing trades — aggressive scalping mode.
"""
import sqlite3
import time
from collections import defaultdict

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row

rows = conn.execute(
    """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
              hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
              entry_time, exit_time
       FROM trades WHERE status='closed' AND trend_direction='aggr'
       ORDER BY exit_time ASC"""
).fetchall()

losses = [r for r in rows if r["pnl_usd"] < 0]
wins = [r for r in rows if r["pnl_usd"] >= 0]

print("=" * 70)
print("DEEP ANALYSIS OF LOSING TRADES (aggressive scalping)")
print("=" * 70)
print(f"\nTotal trades: {len(rows)} | Wins: {len(wins)} | Losses: {len(losses)}")
print(f"Gross profit: ${sum(r['pnl_usd'] for r in wins):.2f}")
print(f"Gross loss:   ${sum(r['pnl_usd'] for r in losses):.2f}")
print(f"Net PnL:      ${sum(r['pnl_usd'] for r in rows):.2f}")

if not losses:
    print("\nNo losing trades to analyze.")
    conn.close()
    exit(0)

# --- 1. LOSSES BY CLOSED_BY ---
print("\n" + "=" * 70)
print("1. LOSSES BY CLOSED_BY (why did we lose?)")
print("=" * 70)
by_cb = defaultdict(list)
for r in losses:
    by_cb[r["closed_by"]].append(r)
for cb in sorted(by_cb.keys()):
    L = by_cb[cb]
    total_loss = sum(r["pnl_usd"] for r in L)
    avg_hold = sum(r["hold_seconds"] for r in L) / len(L) / 60
    avg_score = sum(r["signal_strength"] * 100 for r in L) / len(L)
    print(f"\n  {cb}:")
    print(f"    Count: {len(L)} | Total loss: ${total_loss:.2f} | Avg hold: {avg_hold:.1f}m | Avg score: {avg_score:.1f}")
    print(f"    By symbol: ", end="")
    sym_counts = defaultdict(int)
    for r in L:
        sym_counts[r["symbol"]] += 1
    print(", ".join(f"{s}:{c}" for s, c in sorted(sym_counts.items())))
    print(f"    By side:   ", end="")
    side_counts = defaultdict(int)
    for r in L:
        side_counts[r["side"]] += 1
    print(", ".join(f"{s}:{c}" for s, c in sorted(side_counts.items())))

# --- 2. LARGEST LOSSES (top 15) ---
print("\n" + "=" * 70)
print("2. TOP 15 LARGEST LOSSES (USD)")
print("=" * 70)
sorted_losses = sorted(losses, key=lambda r: r["pnl_usd"])
for i, r in enumerate(sorted_losses[:15], 1):
    ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["exit_time"]))
    score = r["signal_strength"] * 100
    hold_m = r["hold_seconds"] / 60
    print(f"  {i:2d}. {ts} | {r['symbol']:10s} {r['side']:4s} | "
          f"PnL=${r['pnl_usd']:+.2f} | score={score:.0f} RSI={r['rsi_at_entry']:.1f} | "
          f"hold={hold_m:.1f}m | {r['closed_by']}")

# --- 3. LOSSES BY SYMBOL ---
print("\n" + "=" * 70)
print("3. LOSSES BY SYMBOL")
print("=" * 70)
by_sym = defaultdict(list)
for r in losses:
    by_sym[r["symbol"]].append(r)
for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]:
    if sym not in by_sym:
        continue
    L = by_sym[sym]
    total = sum(r["pnl_usd"] for r in L)
    avg_score = sum(r["signal_strength"] * 100 for r in L) / len(L)
    buy_count = sum(1 for r in L if r["side"] == "Buy")
    sell_count = len(L) - buy_count
    print(f"  {sym}: n={len(L)} | loss=${total:.2f} | avg_score={avg_score:.1f} | Buy:{buy_count} Sell:{sell_count}")

# --- 4. LOSSES BY SIDE ---
print("\n" + "=" * 70)
print("4. LOSSES BY SIDE (Buy vs Sell)")
print("=" * 70)
buy_losses = [r for r in losses if r["side"] == "Buy"]
sell_losses = [r for r in losses if r["side"] == "Sell"]
print(f"  Buy:  n={len(buy_losses)} | total=${sum(r['pnl_usd'] for r in buy_losses):.2f} | "
      f"avg_score={sum(r['signal_strength']*100 for r in buy_losses)/len(buy_losses):.1f}" if buy_losses else "  Buy:  n=0")
print(f"  Sell: n={len(sell_losses)} | total=${sum(r['pnl_usd'] for r in sell_losses):.2f} | "
      f"avg_score={sum(r['signal_strength']*100 for r in sell_losses)/len(sell_losses):.1f}" if sell_losses else "  Sell: n=0")

# --- 5. LOSSES BY SCORE BRACKET ---
print("\n" + "=" * 70)
print("5. LOSSES BY SCORE BRACKET")
print("=" * 70)
for lo, hi in [(60, 70), (70, 80), (80, 90), (90, 100), (100, 200)]:
    bracket = [r for r in losses if lo <= r["signal_strength"] * 100 < hi]
    if not bracket:
        continue
    total = sum(r["pnl_usd"] for r in bracket)
    cbs = defaultdict(int)
    for r in bracket:
        cbs[r["closed_by"]] += 1
    print(f"  score {lo}-{hi}: n={len(bracket)} | loss=${total:.2f} | closed_by: {dict(cbs)}")

# --- 6. LOSSES BY HOLD TIME ---
print("\n" + "=" * 70)
print("6. LOSSES BY HOLD TIME")
print("=" * 70)
for lo_m, hi_m in [(0, 2), (2, 5), (5, 10), (10, 15), (15, 30), (30, 999)]:
    h = [r for r in losses if lo_m * 60 <= r["hold_seconds"] < hi_m * 60]
    if not h:
        continue
    total = sum(r["pnl_usd"] for r in h)
    cbs = defaultdict(int)
    for r in h:
        cbs[r["closed_by"]] += 1
    print(f"  {lo_m:2d}-{hi_m:3d}m: n={len(h)} | loss=${total:.2f} | {dict(cbs)}")

# --- 7. LOSSES BY RSI AT ENTRY ---
print("\n" + "=" * 70)
print("7. LOSSES BY RSI AT ENTRY")
print("=" * 70)
rsi_brackets = [(0, 30), (30, 40), (40, 50), (50, 60), (60, 70), (70, 100)]
for lo, hi in rsi_brackets:
    rsi_losses = [r for r in losses if r["rsi_at_entry"] and lo <= r["rsi_at_entry"] < hi]
    if not rsi_losses:
        continue
    buy_n = sum(1 for r in rsi_losses if r["side"] == "Buy")
    sell_n = len(rsi_losses) - buy_n
    total = sum(r["pnl_usd"] for r in rsi_losses)
    print(f"  RSI {lo}-{hi}: n={len(rsi_losses)} | loss=${total:.2f} | Buy:{buy_n} Sell:{sell_n}")

# --- 8. LOSS SEQUENCES (consecutive losses) ---
print("\n" + "=" * 70)
print("8. LOSS SEQUENCES (consecutive losses)")
print("=" * 70)
max_streak = 0
current = 0
for r in rows:
    if r["pnl_usd"] < 0:
        current += 1
        max_streak = max(max_streak, current)
    else:
        current = 0
print(f"  Max consecutive losses: {max_streak}")
streak_counts = defaultdict(int)
current = 0
for r in rows:
    if r["pnl_usd"] < 0:
        current += 1
    else:
        if current > 0:
            streak_counts[current] += 1
        current = 0
if current > 0:
    streak_counts[current] += 1
print(f"  Streak distribution: {dict(sorted(streak_counts.items()))}")

# --- 9. LOSS AFTER WIN vs LOSS AFTER LOSS ---
print("\n" + "=" * 70)
print("9. LOSS CONTEXT (preceded by win or loss?)")
print("=" * 70)
loss_after_win = 0
loss_after_loss = 0
for i, r in enumerate(rows):
    if r["pnl_usd"] >= 0:
        continue
    if i == 0:
        loss_after_win += 1  # first trade
    elif rows[i - 1]["pnl_usd"] >= 0:
        loss_after_win += 1
    else:
        loss_after_loss += 1
print(f"  Loss after win:  n={loss_after_win} | ${sum(r['pnl_usd'] for i,r in enumerate(rows) if r['pnl_usd']<0 and (i==0 or rows[i-1]['pnl_usd']>=0)):.2f}")
print(f"  Loss after loss: n={loss_after_loss} | ${sum(r['pnl_usd'] for i,r in enumerate(rows) if r['pnl_usd']<0 and i>0 and rows[i-1]['pnl_usd']<0):.2f}")

# --- 10. FULL LIST OF ALL LOSSES (for manual review) ---
print("\n" + "=" * 70)
print("10. FULL LIST OF ALL LOSSES (chronological)")
print("=" * 70)
for r in losses:
    ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["exit_time"]))
    score = r["signal_strength"] * 100
    hold_m = r["hold_seconds"] / 60
    rsi = r["rsi_at_entry"] if r["rsi_at_entry"] else 0
    print(f"  {ts} | {r['symbol']:10s} {r['side']:4s} | "
          f"PnL=${r['pnl_usd']:+.2f} | score={score:.0f} RSI={rsi:.1f} | "
          f"hold={hold_m:.1f}m | {r['closed_by']}")

conn.close()
print("\n" + "=" * 70)
print("Analysis complete.")
print("=" * 70)
