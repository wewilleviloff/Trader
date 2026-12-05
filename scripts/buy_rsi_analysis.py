"""Analyze Buy/Sell trades by RSI zone: wins vs losses, overlap."""
import sys
import sqlite3

side_filter = sys.argv[1] if len(sys.argv) > 1 else "Buy"  # "Buy" or "Sell"

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT symbol, side, pnl_usd, pnl_pct, rsi_at_entry, closed_by, hold_seconds "
    "FROM trades WHERE status='closed' AND side=?",
    (side_filter,),
)
rows = cur.fetchall()
conn.close()

rsi_ranges = [
    ("<35", 0, 35),
    ("35-45", 35, 45),
    ("45-55", 45, 55),
    ("55-65", 55, 65),
    ("65-72", 65, 72),
    (">72", 72, 999),
]

print(f"{side_filter.upper()} TRADES: RSI ZONE | WINS cnt   sum$    | LOSSES cnt   sum$    | NET        | WR%")
print("-" * 95)
for label, lo, hi in rsi_ranges:
    zone = [r for r in rows if lo <= r["rsi_at_entry"] < hi]
    wins = [r for r in zone if r["pnl_usd"] >= 0]
    losses = [r for r in zone if r["pnl_usd"] < 0]
    win_sum = sum(r["pnl_usd"] for r in wins)
    loss_sum = sum(r["pnl_usd"] for r in losses)
    wr = len(wins) / len(zone) * 100 if zone else 0
    net = win_sum + loss_sum
    print(
        f"RSI {label:6s} | W: {len(wins):3d}  ${win_sum:+7.2f}   | L: {len(losses):3d}  ${loss_sum:+7.2f}   | ${net:+7.2f}   | {wr:.0f}%"
    )

print()
print("=" * 95)
print("DETAIL: Zones with losses — are there wins in the same zone?")
print("=" * 95)
for label, lo, hi in rsi_ranges:
    zone = [r for r in rows if lo <= r["rsi_at_entry"] < hi]
    wins = [r for r in zone if r["pnl_usd"] >= 0]
    losses = [r for r in zone if r["pnl_usd"] < 0]
    if losses:
        syms_w: dict[str, int] = {}
        syms_l: dict[str, int] = {}
        for r in wins:
            s = r["symbol"]
            syms_w[s] = syms_w.get(s, 0) + 1
        for r in losses:
            s = r["symbol"]
            syms_l[s] = syms_l.get(s, 0) + 1
        print(
            f"RSI {label:6s}: W={len(wins):2d} L={len(losses):2d} | "
            f"Wins by sym: {syms_w} | Losses by sym: {syms_l}"
        )

print()
print("=" * 95)
print("Per-symbol breakdown for zones with both wins and losses")
print("=" * 95)
for label, lo, hi in rsi_ranges:
    zone = [r for r in rows if lo <= r["rsi_at_entry"] < hi]
    wins = [r for r in zone if r["pnl_usd"] >= 0]
    losses = [r for r in zone if r["pnl_usd"] < 0]
    if wins and losses:
        print(f"\n--- RSI {label} ---")
        for sym in sorted(set(r["symbol"] for r in zone)):
            w = [r for r in wins if r["symbol"] == sym]
            l = [r for r in losses if r["symbol"] == sym]
            w_pnl = sum(r["pnl_usd"] for r in w)
            l_pnl = sum(r["pnl_usd"] for r in l)
            print(f"  {sym}: W={len(w)} (${w_pnl:+.2f}) L={len(l)} (${l_pnl:+.2f}) NET=${w_pnl+l_pnl:+.2f}")
