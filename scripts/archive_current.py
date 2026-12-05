"""Archive current trades, create summary, and reset DB for fresh data collection."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

DB_PATH = Path("logs/trades.db")
SUMMARY_PATH = Path("docs/ARCHIVE_PRE_RESET_SUMMARY.md")


def main() -> None:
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
        print("No closed aggr trades found.")
        conn.close()
        return

    wins = [r for r in rows if (r["pnl_usd"] or 0) > 0]
    losses = [r for r in rows if (r["pnl_usd"] or 0) < 0]
    wr = len(wins) / total * 100 if total else 0
    gross_profit = sum(r["pnl_usd"] for r in wins)
    gross_loss = sum(r["pnl_usd"] for r in losses)
    net = gross_profit + gross_loss
    pf = gross_profit / abs(gross_loss) if gross_loss != 0 else float("inf")
    avg_win = gross_profit / len(wins) if wins else 0
    avg_loss = gross_loss / len(losses) if losses else 0
    avg_hold = sum(r["hold_seconds"] or 0 for r in rows) / total / 60

    # By closed_by
    cb_stats: dict[str, dict] = {}
    for r in rows:
        cb = r["closed_by"] or "unknown"
        if cb not in cb_stats:
            cb_stats[cb] = {"n": 0, "wins": 0, "pnl": 0.0}
        cb_stats[cb]["n"] += 1
        cb_stats[cb]["pnl"] += r["pnl_usd"] or 0
        if (r["pnl_usd"] or 0) > 0:
            cb_stats[cb]["wins"] += 1

    # By symbol
    sym_stats: dict[str, dict] = {}
    for r in rows:
        sym = r["symbol"]
        if sym not in sym_stats:
            sym_stats[sym] = {"n": 0, "wins": 0, "pnl": 0.0}
        sym_stats[sym]["n"] += 1
        sym_stats[sym]["pnl"] += r["pnl_usd"] or 0
        if (r["pnl_usd"] or 0) > 0:
            sym_stats[sym]["wins"] += 1

    # By side
    side_stats: dict[str, dict] = {}
    for r in rows:
        s = r["side"]
        if s not in side_stats:
            side_stats[s] = {"n": 0, "wins": 0, "pnl": 0.0}
        side_stats[s]["n"] += 1
        side_stats[s]["pnl"] += r["pnl_usd"] or 0
        if (r["pnl_usd"] or 0) > 0:
            side_stats[s]["wins"] += 1

    first_trade = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[0]["entry_time"]))
    last_trade = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[-1]["exit_time"]))

    md = f"""# Archive Summary (Pre-Reset)

**Period:** {first_trade} — {last_trade}
**Archived:** {time.strftime("%Y-%m-%d %H:%M")}
**Version:** Aggressive Scalping (per-symbol score, BE 0.8 ATR, monitor 1s)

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

| closed_by | n | WR | PnL |
|-----------|---|-----|-----|
"""
    for cb, st in sorted(cb_stats.items(), key=lambda x: -x[1]["n"]):
        wr_cb = st["wins"] / st["n"] * 100 if st["n"] else 0
        md += f"| {cb} | {st['n']} | {wr_cb:.1f}% | ${st['pnl']:.2f} |\n"

    md += "\n---\n\n## By Symbol\n\n| Symbol | n | WR | PnL |\n|--------|---|-----|-----|\n"
    for sym, st in sorted(sym_stats.items(), key=lambda x: -x[1]["n"]):
        wr_s = st["wins"] / st["n"] * 100 if st["n"] else 0
        md += f"| {sym} | {st['n']} | {wr_s:.1f}% | ${st['pnl']:.2f} |\n"

    md += "\n---\n\n## By Side\n\n| Side | n | WR | PnL |\n|------|---|-----|-----|\n"
    for s, st in sorted(side_stats.items()):
        wr_s = st["wins"] / st["n"] * 100 if st["n"] else 0
        md += f"| {s} | {st['n']} | {wr_s:.1f}% | ${st['pnl']:.2f} |\n"

    md += "\n---\n\n*Archived before DB reset for fresh data collection.*\n"

    SUMMARY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(md, encoding="utf-8")
    print(f"Summary written to {SUMMARY_PATH}")

    # Archive DB
    ts = time.strftime("%Y%m%d_%H%M", time.localtime())
    archive_path = Path("logs") / f"trades_archive_{ts}.db"
    import shutil
    shutil.copy2(str(DB_PATH), str(archive_path))
    print(f"Database archived to {archive_path}")

    # Reset: delete all rows
    conn.execute("DELETE FROM trades")
    conn.commit()
    conn.close()
    print("trades.db cleared — ready for fresh data")

    print("\nDone! Start bot to collect new data.")


if __name__ == "__main__":
    main()
