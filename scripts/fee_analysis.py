"""Fee analysis — NOTE: pnl_usd in DB is Bybit closedPnl (already NET after fees).
This script estimates fees for comparison; actual fees are already in pnl_usd."""
import sqlite3
c = sqlite3.connect("logs/trades.db")
c.row_factory = sqlite3.Row

rows = c.execute(
    "SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, closed_by, hold_seconds "
    "FROM trades WHERE status='closed' ORDER BY id"
).fetchall()

FEE_RATE = 0.00055  # Bybit taker fee 0.055%
total_fees = 0.0
total_raw_pnl = 0.0
total_net_pnl = 0.0

print(f"{'#':>4} {'Symbol':10s} {'Entry':>10} {'Exit':>10} {'Qty':>8} {'RawPnL':>9} {'Fee':>7} {'NetPnL':>9} {'Held':>6} {'By'}")
print("-" * 100)

for r in rows:
    notional = r["entry_price"] * r["qty"]
    fee = notional * FEE_RATE * 2  # entry + exit
    raw_pnl = r["pnl_usd"]
    net_pnl = raw_pnl - fee
    held = r["hold_seconds"] or 0

    total_fees += fee
    total_raw_pnl += raw_pnl
    total_net_pnl += net_pnl

    marker = " !!!" if net_pnl < 0 and raw_pnl > 0 else ""
    print(
        f"#{r['id']:>3} {r['symbol']:10s} {r['entry_price']:>10.2f} {r['exit_price']:>10.2f} "
        f"{r['qty']:>8.4f} {raw_pnl:>+9.4f} {fee:>7.4f} {net_pnl:>+9.4f} "
        f"{held:>5.0f}s {r['closed_by']}{marker}"
    )

print("-" * 100)
print(f"Total raw PnL: ${total_raw_pnl:+.4f}")
print(f"Total fees:    ${total_fees:.4f}")
print(f"Total NET PnL: ${total_net_pnl:+.4f}")
print(f"Avg fee/trade: ${total_fees / len(rows):.4f}")
print(f"Fee % of |raw|: {total_fees / max(sum(abs(r['pnl_usd']) for r in rows), 0.01) * 100:.1f}%")

wins_raw = sum(1 for r in rows if r["pnl_usd"] > 0)
wins_net = sum(1 for r in rows if r["pnl_usd"] - r["entry_price"] * r["qty"] * FEE_RATE * 2 > 0)
print(f"\nWin rate (raw):  {wins_raw}/{len(rows)} = {wins_raw / len(rows) * 100:.1f}%")
print(f"Win rate (net):  {wins_net}/{len(rows)} = {wins_net / len(rows) * 100:.1f}%")
