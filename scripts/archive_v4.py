"""Archive v4 data and prepare for v5.

Creates a summary of all v4 trades, renames the DB, and creates a fresh one.
"""
import shutil
import sqlite3
import time
from pathlib import Path

DB_PATH = Path("logs/trades.db")
ARCHIVE_PATH = Path("logs/trades_v4_archive.db")
SUMMARY_PATH = Path("docs/V4_FINAL_SUMMARY.md")


def main():
    if not DB_PATH.exists():
        print("No trades.db found — nothing to archive.")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    rows = conn.execute(
        """SELECT symbol, side, pnl_usd, pnl_pct, hold_seconds, closed_by,
                  signal_strength, rsi_at_entry, entry_time, exit_time
           FROM trades WHERE status='closed' AND trend_direction='aggr'
           ORDER BY exit_time ASC"""
    ).fetchall()

    total = len(rows)
    if total == 0:
        print("No closed trades found.")
        conn.close()
        return

    wins = [r for r in rows if r["pnl_usd"] >= 0]
    losses = [r for r in rows if r["pnl_usd"] < 0]
    wr = len(wins) / total * 100
    gross_profit = sum(r["pnl_usd"] for r in wins)
    gross_loss = sum(r["pnl_usd"] for r in losses)
    net = gross_profit + gross_loss
    pf = gross_profit / abs(gross_loss) if gross_loss != 0 else float("inf")
    avg_win = gross_profit / len(wins) if wins else 0
    avg_loss = gross_loss / len(losses) if losses else 0
    avg_hold = sum(r["hold_seconds"] for r in rows) / total / 60

    # By closed_by
    cb_stats = {}
    for r in rows:
        cb = r["closed_by"]
        if cb not in cb_stats:
            cb_stats[cb] = {"n": 0, "wins": 0, "pnl": 0.0}
        cb_stats[cb]["n"] += 1
        cb_stats[cb]["pnl"] += r["pnl_usd"]
        if r["pnl_usd"] >= 0:
            cb_stats[cb]["wins"] += 1

    # By symbol
    sym_stats = {}
    for r in rows:
        sym = r["symbol"]
        if sym not in sym_stats:
            sym_stats[sym] = {"n": 0, "wins": 0, "pnl": 0.0}
        sym_stats[sym]["n"] += 1
        sym_stats[sym]["pnl"] += r["pnl_usd"]
        if r["pnl_usd"] >= 0:
            sym_stats[sym]["wins"] += 1

    # By side
    side_stats = {}
    for r in rows:
        s = r["side"]
        if s not in side_stats:
            side_stats[s] = {"n": 0, "wins": 0, "pnl": 0.0}
        side_stats[s]["n"] += 1
        side_stats[s]["pnl"] += r["pnl_usd"]
        if r["pnl_usd"] >= 0:
            side_stats[s]["wins"] += 1

    # First 50 vs Last 50
    first50 = rows[:50]
    last50 = rows[-50:]
    f50_wins = [r for r in first50 if r["pnl_usd"] >= 0]
    l50_wins = [r for r in last50 if r["pnl_usd"] >= 0]
    f50_pnl = sum(r["pnl_usd"] for r in first50)
    l50_pnl = sum(r["pnl_usd"] for r in last50)

    first_trade = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[0]["entry_time"]))
    last_trade = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[-1]["exit_time"]))

    md = f"""# V4 Final Summary (Archived)

**Period:** {first_trade} — {last_trade}
**Archived:** {time.strftime("%Y-%m-%d %H:%M")}
**Version:** Aggressive Scalping v4

---

## Overall Performance

| Metric | Value |
|--------|-------|
| Total trades | {total} |
| Wins / Losses | {len(wins)} / {len(losses)} |
| Win Rate | {wr:.1f}% |
| Gross Profit | ${gross_profit:.2f} |
| Gross Loss | ${gross_loss:.2f} |
| **Net PnL** | **${net:.2f}** |
| Profit Factor | {pf:.2f} |
| Avg Win | ${avg_win:.4f} |
| Avg Loss | ${avg_loss:.4f} |
| Avg Hold | {avg_hold:.1f} min |

---

## By closed_by

| closed_by | n | WR | PnL | avg |
|-----------|---|-----|-----|-----|
"""
    for cb, st in sorted(cb_stats.items(), key=lambda x: x[1]["pnl"]):
        cb_wr = st["wins"] / st["n"] * 100
        cb_avg = st["pnl"] / st["n"]
        md += f"| {cb} | {st['n']} | {cb_wr:.1f}% | ${st['pnl']:.2f} | ${cb_avg:.4f} |\n"

    md += "\n---\n\n## By Symbol\n\n| Symbol | n | WR | PnL |\n|--------|---|-----|-----|\n"
    for sym, st in sorted(sym_stats.items(), key=lambda x: x[1]["pnl"]):
        s_wr = st["wins"] / st["n"] * 100
        md += f"| {sym} | {st['n']} | {s_wr:.1f}% | ${st['pnl']:.2f} |\n"

    md += "\n---\n\n## By Side\n\n| Side | n | WR | PnL |\n|------|---|-----|-----|\n"
    for s, st in sorted(side_stats.items()):
        s_wr = st["wins"] / st["n"] * 100
        md += f"| {s} | {st['n']} | {s_wr:.1f}% | ${st['pnl']:.2f} |\n"

    md += f"""
---

## First 50 vs Last 50

| Period | WR | PnL |
|--------|-----|-----|
| First 50 | {len(f50_wins)/50*100:.1f}% | ${f50_pnl:.2f} |
| Last 50 | {len(l50_wins)/50*100:.1f}% | ${l50_pnl:.2f} |

---

## Key Issues (Why v4 Failed)

1. **TP too far** — 3.0x ATR, reached only {cb_stats.get('aggr_TP', {}).get('n', 0)} times
2. **STALE_PROFIT cut winners** — avg win ${avg_win:.4f} vs potential TP avg ~$0.96
3. **exchange_sl_tp dominated losses** — {cb_stats.get('exchange_sl_tp', {}).get('n', 0)} trades, ${cb_stats.get('exchange_sl_tp', {}).get('pnl', 0):.2f}
4. **No chop filter** — traded in ranging/low-volatility conditions
5. **Fixed BE threshold** — 0.25% for all pairs regardless of volatility
6. **RSI too permissive for Sell** — allowed Sell at RSI 35 (oversold)
7. **Monitor too slow** — 7s polling missed trailing opportunities

---

## V5 Changes Applied

1. TP: 3.0x ATR → 2.0x ATR (R:R 1:1.3)
2. Tiered stale-profit (T1/T2/T3 based on % of TP captured)
3. Chop filter (BB squeeze + ATR compression)
4. Monitor: 7s → 3s
5. RSI short min: 35 → 45
6. ATR-based dynamic BE (0.5x ATR threshold)
7. Progressive trailing SL after BE

*This file is a read-only archive. New data collected under v5.*
"""

    SUMMARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(md, encoding="utf-8")
    print(f"Summary written to {SUMMARY_PATH}")

    conn.close()

    # Archive DB
    shutil.copy2(str(DB_PATH), str(ARCHIVE_PATH))
    print(f"Database archived to {ARCHIVE_PATH}")

    # Reset: delete all rows from trades table (keep schema)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("DELETE FROM trades")
    conn.commit()
    conn.close()
    print(f"trades.db cleared — ready for v5")

    # Clear log files
    for log_file in Path("logs").glob("*.log"):
        log_file.write_text("", encoding="utf-8")
        print(f"Cleared {log_file}")

    print("\nDone! Start bot with new v5 settings.")


if __name__ == "__main__":
    main()
