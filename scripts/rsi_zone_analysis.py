"""RSI zone analysis: wins vs losses per RSI range, per symbol."""
import sqlite3

conn = sqlite3.connect("logs/trades.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute(
    "SELECT symbol, side, pnl_usd, pnl_pct, rsi_at_entry, closed_by, hold_seconds "
    "FROM trades WHERE status='closed'"
)
rows = cur.fetchall()
conn.close()

rsi_ranges = [
    ("<40", 0, 40),
    ("40-50", 40, 50),
    ("50-60", 50, 60),
    ("60-65", 60, 65),
    ("65-70", 65, 70),
    (">70", 70, 999),
]

print("RSI ZONE  |  WINS cnt   sum$    |  LOSSES cnt   sum$    |  NET        |  WR%")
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
        f"RSI {label:6s} |  W: {len(wins):3d}  ${win_sum:+8.2f}   |  "
        f"L: {len(losses):3d}  ${loss_sum:+8.2f}   |  ${net:+8.2f}   |  {wr:.0f}%"
    )

print()
print("=" * 95)
print("SYMBOL BREAKDOWN FOR RSI 30-60 (most lossy zone)")
print("=" * 95)
zone = [r for r in rows if 30 <= r["rsi_at_entry"] < 60]
syms: dict[str, dict] = {}
for r in zone:
    s = r["symbol"]
    if s not in syms:
        syms[s] = {"wins": 0, "losses": 0, "w_pnl": 0.0, "l_pnl": 0.0, "sides": {}}
    if r["pnl_usd"] >= 0:
        syms[s]["wins"] += 1
        syms[s]["w_pnl"] += r["pnl_usd"]
    else:
        syms[s]["losses"] += 1
        syms[s]["l_pnl"] += r["pnl_usd"]
    side = r["side"]
    syms[s]["sides"][side] = syms[s]["sides"].get(side, 0) + 1

for s in sorted(syms.keys()):
    d = syms[s]
    total = d["wins"] + d["losses"]
    wr = d["wins"] / total * 100 if total > 0 else 0
    net = d["w_pnl"] + d["l_pnl"]
    print(
        f"  {s:12s}  W:{d['wins']:3d} (${d['w_pnl']:+.2f})  "
        f"L:{d['losses']:3d} (${d['l_pnl']:+.2f})  "
        f"NET=${net:+.2f}  WR={wr:.0f}%  sides={d['sides']}"
    )

print()
print("=" * 95)
print("SYMBOL BREAKDOWN FOR RSI 60-70+ (least lossy zone)")
print("=" * 95)
zone2 = [r for r in rows if r["rsi_at_entry"] >= 60]
syms2: dict[str, dict] = {}
for r in zone2:
    s = r["symbol"]
    if s not in syms2:
        syms2[s] = {"wins": 0, "losses": 0, "w_pnl": 0.0, "l_pnl": 0.0, "sides": {}}
    if r["pnl_usd"] >= 0:
        syms2[s]["wins"] += 1
        syms2[s]["w_pnl"] += r["pnl_usd"]
    else:
        syms2[s]["losses"] += 1
        syms2[s]["l_pnl"] += r["pnl_usd"]
    side = r["side"]
    syms2[s]["sides"][side] = syms2[s]["sides"].get(side, 0) + 1

for s in sorted(syms2.keys()):
    d = syms2[s]
    total = d["wins"] + d["losses"]
    wr = d["wins"] / total * 100 if total > 0 else 0
    net = d["w_pnl"] + d["l_pnl"]
    print(
        f"  {s:12s}  W:{d['wins']:3d} (${d['w_pnl']:+.2f})  "
        f"L:{d['losses']:3d} (${d['l_pnl']:+.2f})  "
        f"NET=${net:+.2f}  WR={wr:.0f}%  sides={d['sides']}"
    )
