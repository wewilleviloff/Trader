import sqlite3
c = sqlite3.connect("logs/trades.db")
c.row_factory = sqlite3.Row
rows = c.execute(
    "SELECT id, symbol, side, entry_price, exit_price, pnl_usd, status, closed_by FROM trades ORDER BY id"
).fetchall()
for r in rows:
    print(
        f"#{r['id']} {r['symbol']:10s} {r['side']:4s} e={r['entry_price']:.4f} "
        f"x={r['exit_price']:.4f} pnl={r['pnl_usd']:+.4f} status={r['status']} by={r['closed_by']}"
    )
