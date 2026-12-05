"""Analyze losses by RSI zone. Run: python -m scripts.rsi_zone_losses"""
import sqlite3
from pathlib import Path
from collections import defaultdict

DB = Path(__file__).resolve().parent.parent / "logs" / "trades.db"


def zone_buy(rsi: float) -> str:
    if rsi < 35:
        return "below_35"
    if rsi < 50:
        return "35-50_ok"
    if rsi < 65:
        return "50-65_dead"
    return "65+_block"


def zone_sell(rsi: float) -> str:
    if rsi < 28:
        return "below_28"
    if rsi < 45:
        return "28-45_ok"
    if rsi < 55:
        return "45-55_dead"
    if rsi <= 65:
        return "55-65_ok"
    return "65+"


def main():
    if not DB.exists():
        print("DB not found:", DB)
        return
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT rsi_at_entry, pnl_usd, side FROM trades
        WHERE status='closed' AND trend_direction='aggr'
          AND rsi_at_entry IS NOT NULL
        """
    ).fetchall()
    conn.close()

    losses = [r for r in rows if r["pnl_usd"] < 0]
    wins = [r for r in rows if r["pnl_usd"] >= 0]

    print(f"Total closed (aggr): {len(rows)} | Wins: {len(wins)} | Losses: {len(losses)}")
    if not losses:
        print("No losses to analyze.")
        return

    b_z = defaultdict(list)
    s_z = defaultdict(list)
    for r in losses:
        rsi = r["rsi_at_entry"]
        if r["side"] == "Buy":
            b_z[zone_buy(rsi)].append(r)
        else:
            s_z[zone_sell(rsi)].append(r)

    print()
    print("=== LOSSES BY RSI ZONE ===")
    print()
    print("BUY losses:")
    for z in ["below_35", "35-50_ok", "50-65_dead", "65+_block"]:
        L = b_z.get(z, [])
        if L:
            total = sum(r["pnl_usd"] for r in L)
            print(f"  {z}: n={len(L)}, total=${total:.2f}")

    print()
    print("SELL losses:")
    for z in ["below_28", "28-45_ok", "45-55_dead", "55-65_ok", "65+"]:
        L = s_z.get(z, [])
        if L:
            total = sum(r["pnl_usd"] for r in L)
            print(f"  {z}: n={len(L)}, total=${total:.2f}")

    # Also show wins by zone for comparison
    print()
    print("=== WINS BY RSI ZONE (for comparison) ===")
    b_w = defaultdict(list)
    s_w = defaultdict(list)
    for r in wins:
        rsi = r["rsi_at_entry"]
        if r["side"] == "Buy":
            b_w[zone_buy(rsi)].append(r)
        else:
            s_w[zone_sell(rsi)].append(r)
    print("BUY wins:", {z: len(L) for z, L in sorted(b_w.items())})
    print("SELL wins:", {z: len(L) for z, L in sorted(s_w.items())})


if __name__ == "__main__":
    main()
