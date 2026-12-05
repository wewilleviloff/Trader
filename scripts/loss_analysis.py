"""Analyze losing trades in a time window."""
import sqlite3
import sys

DB = "logs/trades.db"
# MSK 12:00-14:00 = UTC 09:00-11:00
from datetime import datetime, timezone, timedelta
msk = timezone(timedelta(hours=3))
start_msk = datetime(2026, 3, 4, 12, 0, 0, tzinfo=msk)
end_msk = datetime(2026, 3, 4, 14, 0, 0, tzinfo=msk)
TS_START = start_msk.timestamp()
TS_END = end_msk.timestamp()

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

rows = conn.execute("""
    SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
           entry_time, exit_time, hold_seconds, signal_strength,
           rsi_at_entry, atr_at_entry, trend_direction, closed_by, status
    FROM trades
    WHERE status='closed' AND trend_direction='aggr'
      AND pnl_usd < 0
      AND entry_time >= ? AND entry_time <= ?
    ORDER BY entry_time ASC
""", (TS_START, TS_END)).fetchall()

print(f"=== LOSING TRADES MSK 12:00-14:00 (UTC 09:00-11:00) ===")
print(f"Found {len(rows)} losing trades\n")

if not rows:
    all_trades = conn.execute("""
        SELECT entry_time, exit_time, pnl_usd, symbol, side, status, trend_direction
        FROM trades WHERE status='closed' AND trend_direction='aggr'
        ORDER BY entry_time DESC LIMIT 20
    """).fetchall()
    print("Last 20 trades for reference:")
    for r in all_trades:
        et = datetime.fromtimestamp(r['entry_time'], tz=msk).strftime("%H:%M:%S") if r['entry_time'] else "?"
        print(f"  {et} MSK | {r['symbol']:15s} {r['side']:4s} | PnL ${r['pnl_usd']:+.4f}")
    sys.exit(0)

total_loss = 0
by_symbol = {}
by_side = {}
by_closed_by = {}
rsi_values = []
scores = []

for r in rows:
    score = int(r["signal_strength"] * 100) if r["signal_strength"] else 0
    hold_m = r["hold_seconds"] / 60 if r["hold_seconds"] else 0
    rsi = r["rsi_at_entry"] or 0
    atr = r["atr_at_entry"] or 0
    atr_pct = (atr / r["entry_price"] * 100) if r["entry_price"] > 0 and atr > 0 else 0

    total_loss += r["pnl_usd"]
    rsi_values.append(rsi)
    scores.append(score)

    sym = r["symbol"]
    by_symbol.setdefault(sym, {"n": 0, "pnl": 0})
    by_symbol[sym]["n"] += 1
    by_symbol[sym]["pnl"] += r["pnl_usd"]

    side = r["side"]
    by_side.setdefault(side, {"n": 0, "pnl": 0})
    by_side[side]["n"] += 1
    by_side[side]["pnl"] += r["pnl_usd"]

    cb = r["closed_by"]
    by_closed_by.setdefault(cb, {"n": 0, "pnl": 0})
    by_closed_by[cb]["n"] += 1
    by_closed_by[cb]["pnl"] += r["pnl_usd"]

    # Determine RSI zone
    if rsi < 30:
        rsi_zone = "OVERSOLD (<30)"
    elif rsi < 40:
        rsi_zone = "low (30-40)"
    elif rsi < 50:
        rsi_zone = "neutral-low (40-50)"
    elif rsi < 60:
        rsi_zone = "neutral-high (50-60)"
    elif rsi < 70:
        rsi_zone = "high (60-70)"
    else:
        rsi_zone = "OVERBOUGHT (>70)"

    entry_dt = datetime.fromtimestamp(r["entry_time"], tz=msk).strftime("%H:%M:%S") if r["entry_time"] else "?"
    exit_dt = datetime.fromtimestamp(r["exit_time"], tz=msk).strftime("%H:%M:%S") if r["exit_time"] else "?"

    print(f"#{r['id']:4d} | {sym:15s} {side:5s} | PnL ${r['pnl_usd']:+.4f} ({r['pnl_pct']:+.2f}%)")
    print(f"       Score: {score:3d} | RSI: {rsi:.1f} ({rsi_zone}) | ATR: {atr:.6f} ({atr_pct:.3f}%)")
    print(f"       closed_by: {r['closed_by']} | held: {hold_m:.1f}m")
    print(f"       entry: {entry_dt} MSK | exit: {exit_dt} MSK")
    print()

print("=" * 70)
print(f"SUMMARY: {len(rows)} losses | Total: ${total_loss:.4f}")
print(f"Avg score: {sum(scores)/len(scores):.0f} | Avg RSI: {sum(rsi_values)/len(rsi_values):.1f}")
print()

print("By Symbol:")
for sym, d in sorted(by_symbol.items(), key=lambda x: x[1]["pnl"]):
    print(f"  {sym:15s} | {d['n']} trades | ${d['pnl']:+.4f}")

print("\nBy Side:")
for side, d in sorted(by_side.items(), key=lambda x: x[1]["pnl"]):
    print(f"  {side:5s} | {d['n']} trades | ${d['pnl']:+.4f}")

print("\nBy closed_by:")
for cb, d in sorted(by_closed_by.items(), key=lambda x: x[1]["pnl"]):
    print(f"  {cb:20s} | {d['n']} trades | ${d['pnl']:+.4f}")

# RSI distribution
print("\nRSI Distribution:")
zones = {"<30": 0, "30-40": 0, "40-50": 0, "50-60": 0, "60-70": 0, ">70": 0}
for v in rsi_values:
    if v < 30: zones["<30"] += 1
    elif v < 40: zones["30-40"] += 1
    elif v < 50: zones["40-50"] += 1
    elif v < 60: zones["50-60"] += 1
    elif v < 70: zones["60-70"] += 1
    else: zones[">70"] += 1
for z, n in zones.items():
    if n > 0:
        print(f"  RSI {z:6s}: {n} trades")

# Score distribution
print("\nScore Distribution:")
score_zones = {"<60": 0, "60-70": 0, "70-80": 0, "80-90": 0, "90-100": 0, "100+": 0}
for s in scores:
    if s < 60: score_zones["<60"] += 1
    elif s < 70: score_zones["60-70"] += 1
    elif s < 80: score_zones["70-80"] += 1
    elif s < 90: score_zones["80-90"] += 1
    elif s < 100: score_zones["90-100"] += 1
    else: score_zones["100+"] += 1
for z, n in score_zones.items():
    if n > 0:
        print(f"  Score {z:6s}: {n} trades")

conn.close()
