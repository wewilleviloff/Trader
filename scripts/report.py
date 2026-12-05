"""Full trade analysis with markdown + JSON summary generation.

Implements the algorithm defined in .cursor/rules/analysis.mdc:
  1. Load previous summary (docs/analysis_latest.json)
  2. Fetch all closed aggressive trades
  3. Split wins / losses
  4. Analyze winning patterns (TP vs early close, hold times, conditions)
  5. Analyze losing patterns (SL vs exchange, BE-moved losses, streaks)
  6. Compare win/loss patterns to find actionable insights
  7. Compare with previous summary for deltas
  8. Generate docs/ANALYSIS_SUMMARY.md + docs/analysis_latest.json
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

DB_PATH = Path("logs/trades.db")
TAKER_FEE_RATE = 0.00055


def _load_previous_summary(output_dir: str) -> dict | None:
    path = Path(output_dir) / "analysis_latest.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
    return None


def _fetch_trades(db_path: Path) -> list[sqlite3.Row]:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty,
                  pnl_usd, pnl_pct, hold_seconds, closed_by,
                  signal_strength, rsi_at_entry, atr_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
           ORDER BY exit_time ASC"""
    ).fetchall()
    conn.close()
    return rows


def _safe_avg(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _group_by(rows: list, key: str) -> dict[str, list]:
    groups: dict[str, list] = defaultdict(list)
    for r in rows:
        groups[r[key]].append(r)
    return dict(groups)


def _score_bracket(score: float) -> str:
    s = score * 100
    if s < 70:
        return "60-70"
    if s < 80:
        return "70-80"
    if s < 90:
        return "80-90"
    if s < 100:
        return "90-100"
    return "100+"


def _hold_bucket(hold_sec: float) -> str:
    m = hold_sec / 60
    if m < 2:
        return "0-2m"
    if m < 5:
        return "2-5m"
    if m < 10:
        return "5-10m"
    if m < 15:
        return "10-15m"
    if m < 30:
        return "15-30m"
    return "30m+"


def _group_stats(rows: list) -> dict:
    if not rows:
        return {"n": 0, "wr": 0.0, "pnl": 0.0, "avg": 0.0}
    n = len(rows)
    wins = sum(1 for r in rows if r["pnl_usd"] >= 0)
    pnl = sum(r["pnl_usd"] for r in rows)
    return {
        "n": n,
        "wr": round(wins / n * 100, 1),
        "pnl": round(pnl, 2),
        "avg": round(pnl / n, 4),
    }


def _loss_streaks(rows: list) -> list[int]:
    """Return list of consecutive loss streak lengths."""
    streaks = []
    current = 0
    for r in rows:
        if r["pnl_usd"] < 0:
            current += 1
        else:
            if current > 0:
                streaks.append(current)
            current = 0
    if current > 0:
        streaks.append(current)
    return streaks


def _is_be_moved_loss(r) -> bool:
    """Heuristic: loss likely after BE move — small negative PnL near fee level."""
    if r["pnl_usd"] >= 0:
        return False
    notional = r["entry_price"] * r["qty"]
    fee_cost = notional * TAKER_FEE_RATE * 2
    return abs(r["pnl_usd"]) <= fee_cost * 1.5


def _analyze_wins(wins: list) -> dict:
    by_cb = _group_by(wins, "closed_by")
    cb_stats = {}
    for cb, rows in by_cb.items():
        cb_stats[cb] = {
            **_group_stats(rows),
            "avg_hold_sec": round(_safe_avg([r["hold_seconds"] for r in rows]), 0),
        }

    tp_count = sum(1 for w in wins if w["closed_by"] == "aggr_TP")
    _early_reasons = ("aggr_STALE_T1", "aggr_STALE_T2", "aggr_STALE_T3", "aggr_TIMEOUT")
    bot_early = sum(1 for w in wins if w["closed_by"] in _early_reasons)
    exchange_win = sum(1 for w in wins if w["closed_by"] == "exchange_sl_tp")

    by_score = defaultdict(list)
    for w in wins:
        by_score[_score_bracket(w["signal_strength"])].append(w)
    score_stats = {k: _group_stats(v) for k, v in sorted(by_score.items())}

    by_sym = _group_by(wins, "symbol")
    sym_stats = {k: _group_stats(v) for k, v in sorted(by_sym.items())}

    by_side = _group_by(wins, "side")
    side_stats = {k: _group_stats(v) for k, v in sorted(by_side.items())}

    return {
        "total": len(wins),
        "by_closed_by": cb_stats,
        "tp_count": tp_count,
        "bot_early_count": bot_early,
        "exchange_win_count": exchange_win,
        "by_score": score_stats,
        "by_symbol": sym_stats,
        "by_side": side_stats,
        "avg_score": round(_safe_avg([w["signal_strength"] for w in wins]), 4),
        "avg_rsi": round(_safe_avg([w["rsi_at_entry"] for w in wins]), 2),
        "avg_atr": round(_safe_avg([w["atr_at_entry"] for w in wins]), 6),
        "avg_hold_sec": round(_safe_avg([w["hold_seconds"] for w in wins]), 0),
    }


def _analyze_losses(losses: list) -> dict:
    by_cb = _group_by(losses, "closed_by")
    cb_stats = {}
    for cb, rows in by_cb.items():
        cb_stats[cb] = {
            **_group_stats(rows),
            "avg_hold_sec": round(_safe_avg([r["hold_seconds"] for r in rows]), 0),
        }

    bot_sl = sum(1 for row in losses if row["closed_by"] == "aggr_SL")
    exchange_sl = sum(1 for row in losses if row["closed_by"] == "exchange_sl_tp")
    be_moved_losses = sum(1 for row in losses if _is_be_moved_loss(row))

    by_score = defaultdict(list)
    for row in losses:
        by_score[_score_bracket(row["signal_strength"])].append(row)
    score_stats = {k: _group_stats(v) for k, v in sorted(by_score.items())}

    by_sym = _group_by(losses, "symbol")
    sym_stats = {k: _group_stats(v) for k, v in sorted(by_sym.items())}

    by_side = _group_by(losses, "side")
    side_stats = {k: _group_stats(v) for k, v in sorted(by_side.items())}

    by_hold = defaultdict(list)
    for row in losses:
        by_hold[_hold_bucket(row["hold_seconds"])].append(row)
    hold_stats = {k: _group_stats(v) for k, v in sorted(by_hold.items(), key=lambda x: x[0])}

    return {
        "total": len(losses),
        "by_closed_by": cb_stats,
        "bot_sl_count": bot_sl,
        "exchange_sl_count": exchange_sl,
        "be_moved_losses": be_moved_losses,
        "by_score": score_stats,
        "by_symbol": sym_stats,
        "by_side": side_stats,
        "by_hold_time": hold_stats,
        "avg_score": round(_safe_avg([r["signal_strength"] for r in losses]), 4),
        "avg_rsi": round(_safe_avg([r["rsi_at_entry"] for r in losses]), 2),
        "avg_atr": round(_safe_avg([r["atr_at_entry"] for r in losses]), 6),
        "avg_hold_sec": round(_safe_avg([r["hold_seconds"] for r in losses]), 0),
    }


def _find_toxic_patterns(rows: list) -> list[dict]:
    """Find symbol+side combos with WR < 35% (min 5 trades)."""
    combos: dict[str, list] = defaultdict(list)
    for r in rows:
        key = f"{r['symbol']}_{r['side']}"
        combos[key].append(r)

    toxic = []
    for key, trades in combos.items():
        if len(trades) < 5:
            continue
        wins = sum(1 for t in trades if t["pnl_usd"] >= 0)
        wr = wins / len(trades) * 100
        if wr < 35:
            symbol, side = key.rsplit("_", 1)
            toxic.append({
                "symbol": symbol,
                "side": side,
                "n": len(trades),
                "wr": round(wr, 1),
                "pnl": round(sum(t["pnl_usd"] for t in trades), 2),
            })
    return sorted(toxic, key=lambda x: x["pnl"])


def _find_strong_patterns(rows: list) -> list[dict]:
    """Find symbol+side combos with WR > 65% (min 5 trades)."""
    combos: dict[str, list] = defaultdict(list)
    for r in rows:
        key = f"{r['symbol']}_{r['side']}"
        combos[key].append(r)

    strong = []
    for key, trades in combos.items():
        if len(trades) < 5:
            continue
        wins = sum(1 for t in trades if t["pnl_usd"] >= 0)
        wr = wins / len(trades) * 100
        if wr > 65:
            symbol, side = key.rsplit("_", 1)
            strong.append({
                "symbol": symbol,
                "side": side,
                "n": len(trades),
                "wr": round(wr, 1),
                "pnl": round(sum(t["pnl_usd"] for t in trades), 2),
            })
    return sorted(strong, key=lambda x: x["pnl"], reverse=True)


def _build_recommendations(
    win_analysis: dict,
    loss_analysis: dict,
    toxic: list[dict],
    strong: list[dict],
    all_rows: list,
) -> list[str]:
    recs = []

    if win_analysis["avg_score"] > loss_analysis["avg_score"] + 0.05:
        diff = (win_analysis["avg_score"] - loss_analysis["avg_score"]) * 100
        recs.append(
            f"Score filter works: wins avg score {win_analysis['avg_score']*100:.0f} "
            f"vs losses {loss_analysis['avg_score']*100:.0f} (+{diff:.0f}). "
            f"Consider raising min_score."
        )

    if loss_analysis["be_moved_losses"] > 0:
        pct = loss_analysis["be_moved_losses"] / max(loss_analysis["total"], 1) * 100
        recs.append(
            f"{loss_analysis['be_moved_losses']} losses ({pct:.0f}%) appear to be BE-moved SL hits. "
            f"Consider widening BE threshold to reduce false exits."
        )

    if loss_analysis["exchange_sl_count"] > loss_analysis["bot_sl_count"] * 2:
        exch = loss_analysis["exchange_sl_count"]
        bot = loss_analysis["bot_sl_count"]
        recs.append(
            f"Exchange SL dominates losses ({exch} vs bot SL {bot}). "
            f"Bot may not be monitoring fast enough or SL is too tight."
        )

    for t in toxic:
        recs.append(
            f"Toxic pattern: {t['symbol']} {t['side']} — {t['n']} trades, "
            f"WR {t['wr']}%, PnL ${t['pnl']:+.2f}. Consider blocking or tightening filters."
        )

    if win_analysis["tp_count"] < win_analysis["bot_early_count"] * 0.1:
        recs.append(
            f"TP rarely reached ({win_analysis['tp_count']} vs {win_analysis['bot_early_count']} early closes). "
            f"Consider reducing TP distance or adjusting stale-profit tiers."
        )

    avg_hold_w = win_analysis["avg_hold_sec"]
    avg_hold_l = loss_analysis["avg_hold_sec"]
    if avg_hold_w > 0 and avg_hold_l > 0 and avg_hold_l < avg_hold_w * 0.5:
        recs.append(
            f"Losses are fast (avg {avg_hold_l/60:.1f}m vs wins {avg_hold_w/60:.1f}m). "
            f"Quick SL hits suggest entry timing issues."
        )

    streaks = _loss_streaks(all_rows)
    if streaks:
        max_streak = max(streaks)
        if max_streak >= 5:
            recs.append(
                f"Max loss streak: {max_streak}. "
                f"Consider stronger circuit breaker or longer cooldowns."
            )

    if not recs:
        recs.append("No critical issues detected. Continue monitoring.")

    return recs


def _compute_deltas(current: dict, previous: dict) -> dict:
    deltas = {}
    for key in ("wr", "net_pnl", "avg_win", "avg_loss", "profit_factor"):
        old = previous.get(key, 0)
        new = current.get(key, 0)
        deltas[key] = round(new - old, 4)
    deltas["trades_added"] = current.get("total_trades", 0) - previous.get("total_trades", 0)
    return deltas


def _generate_json_summary(
    all_rows: list,
    wins: list,
    losses: list,
    win_analysis: dict,
    loss_analysis: dict,
    recommendations: list[str],
) -> dict:
    total = len(all_rows)
    gross_profit = sum(r["pnl_usd"] for r in wins)
    gross_loss = sum(r["pnl_usd"] for r in losses)
    net_pnl = gross_profit + gross_loss
    pf = abs(gross_profit / gross_loss) if gross_loss != 0 else float("inf")

    by_cb_all = _group_by(all_rows, "closed_by")
    by_sym_all = _group_by(all_rows, "symbol")
    by_side_all = _group_by(all_rows, "side")

    return {
        "version": "v5",
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "total_trades": total,
        "wins": len(wins),
        "losses": len(losses),
        "wr": round(len(wins) / total * 100, 1) if total else 0,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "net_pnl": round(net_pnl, 2),
        "profit_factor": round(pf, 2) if pf != float("inf") else 999.0,
        "avg_win": round(gross_profit / len(wins), 4) if wins else 0,
        "avg_loss": round(gross_loss / len(losses), 4) if losses else 0,
        "avg_hold_win_sec": win_analysis["avg_hold_sec"],
        "avg_hold_loss_sec": loss_analysis["avg_hold_sec"],
        "by_closed_by": {k: _group_stats(v) for k, v in sorted(by_cb_all.items())},
        "by_symbol": {k: _group_stats(v) for k, v in sorted(by_sym_all.items())},
        "by_side": {k: _group_stats(v) for k, v in sorted(by_side_all.items())},
        "win_patterns": {
            "avg_score": win_analysis["avg_score"],
            "avg_rsi": win_analysis["avg_rsi"],
            "avg_hold_sec": win_analysis["avg_hold_sec"],
        },
        "loss_patterns": {
            "avg_score": loss_analysis["avg_score"],
            "avg_rsi": loss_analysis["avg_rsi"],
            "avg_hold_sec": loss_analysis["avg_hold_sec"],
            "be_moved_losses": loss_analysis["be_moved_losses"],
        },
        "recommendations": recommendations,
    }


def _fmt_delta(val: float, fmt: str = "+.2f", suffix: str = "") -> str:
    if val == 0:
        return "—"
    return f"{val:{fmt}}{suffix}"


def _generate_markdown(
    summary: dict,
    win_analysis: dict,
    loss_analysis: dict,
    toxic: list[dict],
    strong: list[dict],
    all_rows: list,
    deltas: dict | None,
    previous: dict | None,
) -> str:
    lines = [
        "# Trade Analysis Summary",
        "",
        f"**Date:** {summary['date']}  ",
        f"**Version:** {summary['version']}  ",
        f"**Total trades:** {summary['total_trades']}",
        "",
        "---",
        "",
        "## 1. Overall Performance",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Total trades | {summary['total_trades']} |",
        f"| Wins / Losses | {summary['wins']} / {summary['losses']} |",
        f"| Win Rate | {summary['wr']}% |",
        f"| Gross Profit | ${summary['gross_profit']:.2f} |",
        f"| Gross Loss | ${summary['gross_loss']:.2f} |",
        f"| **Net PnL** | **${summary['net_pnl']:.2f}** |",
        f"| Profit Factor | {summary['profit_factor']:.2f} |",
        f"| Avg Win | ${summary['avg_win']:.4f} |",
        f"| Avg Loss | ${summary['avg_loss']:.4f} |",
        f"| Avg Hold (win) | {summary['avg_hold_win_sec']/60:.1f} min |",
        f"| Avg Hold (loss) | {summary['avg_hold_loss_sec']/60:.1f} min |",
        "",
    ]

    if deltas and previous:
        p_wr = previous.get("wr", 0)
        p_pnl = previous.get("net_pnl", 0)
        p_aw = previous.get("avg_win", 0)
        p_al = previous.get("avg_loss", 0)
        p_pf = previous.get("profit_factor", 0)
        p_n = previous.get("total_trades", 0)
        d_wr = _fmt_delta(deltas["wr"], "+.1f", "%")
        d_pnl = _fmt_delta(deltas["net_pnl"], "+.2f", "")
        d_aw = _fmt_delta(deltas["avg_win"], "+.4f", "")
        d_al = _fmt_delta(deltas["avg_loss"], "+.4f", "")
        d_pf = _fmt_delta(deltas["profit_factor"], "+.2f", "")
        d_n = _fmt_delta(deltas["trades_added"], "+d", "")
        lines += [
            f"### vs Previous Analysis ({previous.get('date', '?')})",
            "",
            "| Metric | Previous | Current | Delta |",
            "|--------|----------|---------|-------|",
            f"| Win Rate | {p_wr}% | {summary['wr']}% | {d_wr} |",
            f"| Net PnL | ${p_pnl:.2f} | ${summary['net_pnl']:.2f} | {d_pnl} |",
            f"| Avg Win | ${p_aw:.4f} | ${summary['avg_win']:.4f} | {d_aw} |",
            f"| Avg Loss | ${p_al:.4f} | ${summary['avg_loss']:.4f} | {d_al} |",
            f"| Profit Factor | {p_pf:.2f} | {summary['profit_factor']:.2f} | {d_pf} |",
            f"| Trades | {p_n} | {summary['total_trades']} | {d_n} |",
            "",
        ]

    # Wins analysis
    lines += [
        "---",
        "",
        f"## 2. Winning Trades Analysis ({win_analysis['total']})",
        "",
        "### How wins were closed",
        "",
        "| Method | Count | Avg Hold |",
        "|--------|-------|----------|",
        f"| TP reached (aggr_TP) | {win_analysis['tp_count']} | — |",
        f"| Bot early close (STALE/TIMEOUT) | {win_analysis['bot_early_count']} | — |",
        f"| Exchange TP (exchange_sl_tp) | {win_analysis['exchange_win_count']} | — |",
        "",
        "### By closed_by (wins)",
        "",
        "| closed_by | n | PnL | Avg | Avg Hold |",
        "|-----------|---|-----|-----|----------|",
    ]
    for cb, st in win_analysis["by_closed_by"].items():
        lines.append(f"| {cb} | {st['n']} | ${st['pnl']:.2f} | ${st['avg']:.4f} | {st['avg_hold_sec']/60:.1f}m |")

    lines += [
        "",
        "### Win conditions (averages)",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Avg Score | {win_analysis['avg_score']*100:.0f} |",
        f"| Avg RSI at entry | {win_analysis['avg_rsi']:.1f} |",
        f"| Avg Hold | {win_analysis['avg_hold_sec']/60:.1f} min |",
        "",
    ]

    # Losses analysis
    lines += [
        "---",
        "",
        f"## 3. Losing Trades Analysis ({loss_analysis['total']})",
        "",
        "### How losses occurred",
        "",
        "| Method | Count |",
        "|--------|-------|",
        f"| Bot SL (aggr_SL) | {loss_analysis['bot_sl_count']} |",
        f"| Exchange SL (exchange_sl_tp) | {loss_analysis['exchange_sl_count']} |",
        f"| BE-moved SL hits | {loss_analysis['be_moved_losses']} |",
        "",
        "### By closed_by (losses)",
        "",
        "| closed_by | n | PnL | Avg | Avg Hold |",
        "|-----------|---|-----|-----|----------|",
    ]
    for cb, st in loss_analysis["by_closed_by"].items():
        lines.append(f"| {cb} | {st['n']} | ${st['pnl']:.2f} | ${st['avg']:.4f} | {st['avg_hold_sec']/60:.1f}m |")

    lines += [
        "",
        "### By hold time (losses)",
        "",
        "| Hold | n | PnL | Avg |",
        "|------|---|-----|-----|",
    ]
    for bucket, st in loss_analysis.get("by_hold_time", {}).items():
        lines.append(f"| {bucket} | {st['n']} | ${st['pnl']:.2f} | ${st['avg']:.4f} |")

    lines += [
        "",
        "### Loss conditions (averages)",
        "",
        "| Metric | Value |",
        "|--------|-------|",
        f"| Avg Score | {loss_analysis['avg_score']*100:.0f} |",
        f"| Avg RSI at entry | {loss_analysis['avg_rsi']:.1f} |",
        f"| Avg Hold | {loss_analysis['avg_hold_sec']/60:.1f} min |",
        "",
    ]

    # Loss streaks
    streaks = _loss_streaks(all_rows)
    if streaks:
        max_s = max(streaks)
        avg_s = sum(streaks) / len(streaks)
        lines += [
            "### Loss streaks",
            "",
            "| Metric | Value |",
            "|--------|-------|",
            f"| Max streak | {max_s} |",
            f"| Avg streak | {avg_s:.1f} |",
            f"| Total streak events | {len(streaks)} |",
            "",
        ]

    # Comparison
    w_sc = win_analysis["avg_score"] * 100
    l_sc = loss_analysis["avg_score"] * 100
    w_rsi = win_analysis["avg_rsi"]
    l_rsi = loss_analysis["avg_rsi"]
    w_hm = win_analysis["avg_hold_sec"] / 60
    l_hm = loss_analysis["avg_hold_sec"] / 60
    lines += [
        "---",
        "",
        "## 4. Win vs Loss Pattern Comparison",
        "",
        "| Metric | Wins | Losses | Delta |",
        "|--------|------|--------|-------|",
        f"| Avg Score | {w_sc:.0f} | {l_sc:.0f} | {w_sc - l_sc:+.0f} |",
        f"| Avg RSI | {w_rsi:.1f} | {l_rsi:.1f} | {w_rsi - l_rsi:+.1f} |",
        f"| Avg Hold | {w_hm:.1f}m | {l_hm:.1f}m | {w_hm - l_hm:+.1f}m |",
        "",
    ]

    # By symbol
    lines += [
        "---",
        "",
        "## 5. By Symbol",
        "",
        "| Symbol | n | WR | PnL | Avg |",
        "|--------|---|-----|-----|-----|",
    ]
    for sym, st in summary["by_symbol"].items():
        lines.append(f"| {sym} | {st['n']} | {st['wr']}% | ${st['pnl']:.2f} | ${st['avg']:.4f} |")

    # By side
    lines += [
        "",
        "## 6. By Side",
        "",
        "| Side | n | WR | PnL | Avg |",
        "|------|---|-----|-----|-----|",
    ]
    for side, st in summary["by_side"].items():
        lines.append(f"| {side} | {st['n']} | {st['wr']}% | ${st['pnl']:.2f} | ${st['avg']:.4f} |")

    # Toxic / Strong
    if toxic:
        lines += [
            "",
            "---",
            "",
            "## 7. Toxic Patterns (WR < 35%, min 5 trades)",
            "",
            "| Symbol | Side | n | WR | PnL |",
            "|--------|------|---|-----|-----|",
        ]
        for t in toxic:
            lines.append(f"| {t['symbol']} | {t['side']} | {t['n']} | {t['wr']}% | ${t['pnl']:.2f} |")

    if strong:
        lines += [
            "",
            "## 8. Strong Patterns (WR > 65%, min 5 trades)",
            "",
            "| Symbol | Side | n | WR | PnL |",
            "|--------|------|---|-----|-----|",
        ]
        for s in strong:
            lines.append(f"| {s['symbol']} | {s['side']} | {s['n']} | {s['wr']}% | ${s['pnl']:.2f} |")

    # Recommendations
    lines += [
        "",
        "---",
        "",
        "## Recommendations",
        "",
    ]
    for i, rec in enumerate(summary["recommendations"], 1):
        lines.append(f"{i}. {rec}")

    lines += [
        "",
        "---",
        "",
        "*Generated by `python -m scripts report`*",
    ]

    return "\n".join(lines) + "\n"


def run_report(output_dir: str = "docs") -> None:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    print("Loading previous summary...")
    previous = _load_previous_summary(output_dir)
    if previous:
        print(f"  Found previous: {previous.get('date', '?')} — {previous.get('total_trades', '?')} trades")
    else:
        print("  No previous summary found.")

    print("Fetching trades from DB...")
    all_rows = _fetch_trades(DB_PATH)
    if not all_rows:
        print("No closed aggressive trades found in DB.")
        return

    wins = [r for r in all_rows if r["pnl_usd"] >= 0]
    losses = [r for r in all_rows if r["pnl_usd"] < 0]
    print(f"  Total: {len(all_rows)} | Wins: {len(wins)} | Losses: {len(losses)}")

    print("Analyzing winning trades...")
    win_analysis = _analyze_wins(wins)

    print("Analyzing losing trades...")
    loss_analysis = _analyze_losses(losses)

    print("Finding patterns...")
    toxic = _find_toxic_patterns(all_rows)
    strong = _find_strong_patterns(all_rows)

    print("Building recommendations...")
    recommendations = _build_recommendations(win_analysis, loss_analysis, toxic, strong, all_rows)

    print("Generating JSON summary...")
    summary = _generate_json_summary(all_rows, wins, losses, win_analysis, loss_analysis, recommendations)

    deltas = _compute_deltas(summary, previous) if previous else None

    print("Generating markdown report...")
    md = _generate_markdown(summary, win_analysis, loss_analysis, toxic, strong, all_rows, deltas, previous)

    md_path = out / "ANALYSIS_SUMMARY.md"
    md_path.write_text(md, encoding="utf-8")
    print(f"  Written: {md_path}")

    json_path = out / "analysis_latest.json"
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  Written: {json_path}")

    print()
    print("=" * 60)
    print(f"Net PnL: ${summary['net_pnl']:.2f}  |  WR: {summary['wr']}%  |  PF: {summary['profit_factor']:.2f}")
    print(f"Wins: {summary['wins']}  |  Losses: {summary['losses']}  |  Total: {summary['total_trades']}")
    if deltas:
        d_p = _fmt_delta(deltas["net_pnl"])
        d_w = _fmt_delta(deltas["wr"], "+.1f", "%")
        print(f"vs previous: PnL {d_p}  |  WR {d_w}  |  +{deltas['trades_added']} trades")
    print(f"Recommendations: {len(recommendations)}")
    for i, rec in enumerate(recommendations, 1):
        print(f"  {i}. {rec}")
    print("=" * 60)


if __name__ == "__main__":
    run_report()
