"""
Анализ сделок за период: убыточные vs прибыльные, по часам, общие паттерны.

Запуск:
  python -m scripts.analyze_period
  python -m scripts.analyze_period --from "2026-03-04T21:00" --to "2026-03-05T18:40" --tz 3

Время по умолчанию — MSK (UTC+3): 21:00 4 марта — 18:40 5 марта.
"""
from __future__ import annotations

import argparse
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "logs" / "trades.db"
TAKER_FEE_RATE = 0.00055

# Порог "прошли все индикаторы" — score >= 80
HIGH_SCORE_THRESHOLD = 80


def parse_args():
    p = argparse.ArgumentParser(description="Анализ сделок за период")
    p.add_argument(
        "--from",
        dest="date_from",
        default="2026-03-04T21:00",
        help="Начало периода (ISO, локальное время)",
    )
    p.add_argument(
        "--to",
        dest="date_to",
        default="2026-03-05T18:40",
        help="Конец периода (ISO)",
    )
    p.add_argument("--tz", type=int, default=3, help="Часовой пояс (MSK=3)")
    p.add_argument("--db", type=Path, default=DB_PATH, help="Путь к trades.db")
    p.add_argument("-o", "--output", type=Path, help="Путь к MD отчёту")
    return p.parse_args()


def _parse_iso(s: str) -> datetime:
    s = (s or "").replace(" ", "T")[:16]
    parts = s.split("T")
    y, m, d = map(int, parts[0].split("-"))
    h, mi = map(int, parts[1].split(":")) if len(parts) > 1 else (0, 0)
    return datetime(y, m, d, h, mi, 0)


def to_unix(dt: datetime, tz_hours: int) -> float:
    tz = timezone(timedelta(hours=tz_hours))
    return dt.replace(tzinfo=tz).timestamp()


def fetch_trades(conn: sqlite3.Connection, ts_start: float, ts_end: float) -> list:
    cur = conn.execute(
        """
        SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
               entry_time, exit_time, hold_seconds, signal_strength,
               rsi_at_entry, atr_at_entry, trend_direction, closed_by, status
        FROM trades
        WHERE status = 'closed'
          AND trend_direction = 'aggr'
          AND entry_time >= ? AND entry_time <= ?
        ORDER BY entry_time
        """,
        (ts_start, ts_end),
    )
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def hour_from_ts(ts: float | None, tz_hours: int) -> int | None:
    if ts is None:
        return None
    tz = timezone(timedelta(hours=tz_hours))
    return datetime.fromtimestamp(ts, tz=tz).hour


def _score(r: dict) -> float:
    s = r.get("signal_strength")
    return (s or 0) * 100


def _is_high_score(r: dict) -> bool:
    return _score(r) >= HIGH_SCORE_THRESHOLD


def _hold_min(r: dict) -> float:
    return (r.get("hold_seconds") or 0) / 60


def run_analysis(args) -> str:
    if not args.db.exists():
        return f"БД не найдена: {args.db}"

    dt_from = _parse_iso(args.date_from)
    dt_to = _parse_iso(args.date_to)
    ts_start = to_unix(dt_from, args.tz)
    ts_end = to_unix(dt_to, args.tz)

    conn = sqlite3.connect(str(args.db))
    trades = fetch_trades(conn, ts_start, ts_end)
    conn.close()

    if not trades:
        return f"Нет сделок в периоде {args.date_from} — {args.date_to}"

    winners = [t for t in trades if (t.get("pnl_usd") or 0) > 0]
    losers = [t for t in trades if (t.get("pnl_usd") or 0) < 0]
    breakeven = [t for t in trades if (t.get("pnl_usd") or 0) == 0]

    total_pnl = sum((t.get("pnl_usd") or 0) for t in trades)
    n = len(trades)
    wr = len(winners) / n * 100 if n else 0

    lines = [
        "# Анализ сделок за период",
        "",
        f"**Период:** {args.date_from} — {args.date_to} (MSK)",
        f"**Всего сделок:** {n} | **WR:** {wr:.1f}% | **Суммарный PnL:** ${total_pnl:.2f}",
        f"**Прибыльных:** {len(winners)} | **Убыточных:** {len(losers)} | **В ноль:** {len(breakeven)}",
        "",
        "---",
        "",
    ]

    # === УБЫТОЧНЫЕ СДЕЛКИ ===
    lines += ["## 1. Анализ убыточных сделок", ""]

    if losers:
        avg_loss = sum(abs(t["pnl_usd"]) for t in losers) / len(losers)
        avg_hold_l = sum(t.get("hold_seconds") or 0 for t in losers) / len(losers)
        gross_loss = sum(t["pnl_usd"] for t in losers)

        lines += [
            "### 1.1 Сводка",
            "",
            "| Метрика | Значение |",
            "|---------|----------|",
            f"| Средний убыток | ${avg_loss:.2f} |",
            f"| Средняя длительность | {avg_hold_l/60:.1f} мин |",
            f"| Суммарный убыток | ${gross_loss:.2f} |",
            "",
        ]

        # По closed_by
        by_closed = defaultdict(list)
        for t in losers:
            by_closed[t.get("closed_by") or "unknown"].append(t)

        lines += ["### 1.2 Как закрыты (closed_by)", "", "| closed_by | n | Сумма | Средний | Avg hold |", "|-----------|---|-------|---------|----------|"]
        for cb in sorted(by_closed.keys(), key=lambda k: -len(by_closed[k])):
            L = by_closed[cb]
            s = sum(r["pnl_usd"] for r in L)
            a = s / len(L)
            h = sum(r.get("hold_seconds") or 0 for r in L) / len(L) / 60
            lines.append(f"| {cb} | {len(L)} | ${s:.2f} | ${a:.2f} | {h:.1f}m |")

        # По score
        by_score = defaultdict(list)
        for t in losers:
            sc = int(_score(t) // 10) * 10
            by_score[sc].append(t)
        lines += ["", "### 1.3 По score при входе", "", "| Score | n | Сумма | Avg |", "|-------|---|-------|-----|"]
        for sc in sorted(by_score.keys()):
            L = by_score[sc]
            s = sum(r["pnl_usd"] for r in L)
            lines.append(f"| {sc}-{sc+9} | {len(L)} | ${s:.2f} | ${s/len(L):.2f} |")

        # По RSI
        rsi_vals = [t.get("rsi_at_entry") for t in losers if t.get("rsi_at_entry") is not None]
        if rsi_vals:
            avg_rsi = sum(rsi_vals) / len(rsi_vals)
            lines += ["", f"**Средний RSI при входе (убытки):** {avg_rsi:.1f}", ""]

        # По длительности
        by_hold = defaultdict(list)
        for t in losers:
            m = _hold_min(t)
            if m < 2:
                b = "0-2m"
            elif m < 5:
                b = "2-5m"
            elif m < 10:
                b = "5-10m"
            elif m < 15:
                b = "10-15m"
            else:
                b = "15m+"
            by_hold[b].append(t)
        lines += ["### 1.4 По длительности удержания", "", "| Длительность | n | Сумма |", "|--------------|---|-------|"]
        for b in ["0-2m", "2-5m", "5-10m", "10-15m", "15m+"]:
            if b in by_hold:
                L = by_hold[b]
                lines.append(f"| {b} | {len(L)} | ${sum(r['pnl_usd'] for r in L):.2f} |")

        # По символу
        by_sym = defaultdict(list)
        for t in losers:
            by_sym[t["symbol"]].append(t)
        lines += ["", "### 1.5 По символу", "", "| Symbol | n | Сумма | Avg |", "|--------|---|-------|-----|"]
        for sym in sorted(by_sym.keys(), key=lambda s: sum(r["pnl_usd"] for r in by_sym[s])):
            L = by_sym[sym]
            s = sum(r["pnl_usd"] for r in L)
            lines.append(f"| {sym} | {len(L)} | ${s:.2f} | ${s/len(L):.2f} |")

        # По side
        buy_l = [t for t in losers if t["side"] == "Buy"]
        sell_l = [t for t in losers if t["side"] == "Sell"]
        lines += ["", "### 1.6 По направлению", "", f"- **Buy:** {len(buy_l)} сделок, ${sum(r['pnl_usd'] for r in buy_l):.2f}", f"- **Sell:** {len(sell_l)} сделок, ${sum(r['pnl_usd'] for r in sell_l):.2f}", ""]

        # ВАЖНО: Прошли все индикаторы (высокий score), но убыточны
        high_score_losers = [t for t in losers if _is_high_score(t)]
        lines += [
            "### 1.7 ВАЖНО: убыточные с высоким score (>=80) — прошли индикаторы, но проиграли",
            "",
        ]
        if high_score_losers:
            lines += [
                f"Таких сделок: **{len(high_score_losers)}** из {len(losers)} ({len(high_score_losers)/len(losers)*100:.0f}%)",
                "",
                "| Время | Symbol | Side | PnL | Score | RSI | Hold | closed_by |",
                "|-------|--------|------|-----|-------|-----|------|-----------|",
            ]
            for t in sorted(high_score_losers, key=lambda x: x["entry_time"]):
                ts = datetime.fromtimestamp(t["entry_time"], tz=timezone(timedelta(hours=args.tz)))
                lines.append(
                    f"| {ts.strftime('%H:%M')} | {t['symbol']} | {t['side']} | ${t['pnl_usd']:.2f} | "
                    f"{_score(t):.0f} | {t.get('rsi_at_entry') or 0:.1f} | {_hold_min(t):.1f}m | {t.get('closed_by') or ''} |"
                )
            # Общие черты
            avg_sc = sum(_score(t) for t in high_score_losers) / len(high_score_losers)
            avg_r = sum(t.get("rsi_at_entry") or 0 for t in high_score_losers) / len(high_score_losers)
            avg_h = sum(_hold_min(t) for t in high_score_losers) / len(high_score_losers)
            by_cb_hs = defaultdict(int)
            for t in high_score_losers:
                by_cb_hs[t.get("closed_by") or "?"] += 1
            lines += [
                "",
                f"**Общее у высокоскоровых убытков:** avg score={avg_sc:.0f}, avg RSI={avg_r:.1f}, avg hold={avg_h:.1f}m",
                f"closed_by: {dict(by_cb_hs)}",
                "",
            ]
        else:
            lines += ["Нет убыточных сделок с score >= 80.", ""]

        # Топ-15 крупнейших убытков
        top_losses = sorted(losers, key=lambda x: x["pnl_usd"])[:15]
        lines += ["### 1.8 Топ-15 крупнейших убытков", "", "| # | Время | Symbol | Side | PnL | Score | RSI | Hold | closed_by |", "|---|-------|--------|------|-----|-------|-----|------|-----------|"]
        for i, t in enumerate(top_losses, 1):
            ts = datetime.fromtimestamp(t["entry_time"], tz=timezone(timedelta(hours=args.tz)))
            lines.append(
                f"| {i} | {ts.strftime('%H:%M')} | {t['symbol']} | {t['side']} | ${t['pnl_usd']:.2f} | "
                f"{_score(t):.0f} | {t.get('rsi_at_entry') or 0:.1f} | {_hold_min(t):.1f}m | {t.get('closed_by') or ''} |"
            )
        lines.append("")
    else:
        lines += ["Нет убыточных сделок.", ""]

    # === ПРИБЫЛЬНЫЕ СДЕЛКИ ===
    lines += ["---", "", "## 2. Анализ прибыльных сделок", ""]

    if winners:
        avg_win = sum(t["pnl_usd"] for t in winners) / len(winners)
        avg_hold_w = sum(t.get("hold_seconds") or 0 for t in winners) / len(winners)
        gross_profit = sum(t["pnl_usd"] for t in winners)

        lines += [
            "### 2.1 Сводка",
            "",
            "| Метрика | Значение |",
            "|---------|----------|",
            f"| Средняя прибыль | ${avg_win:.2f} |",
            f"| Средняя длительность | {avg_hold_w/60:.1f} мин |",
            f"| Суммарная прибыль | ${gross_profit:.2f} |",
            "",
        ]

        by_closed_w = defaultdict(list)
        for t in winners:
            by_closed_w[t.get("closed_by") or "unknown"].append(t)
        lines += ["### 2.2 Как закрыты (closed_by)", "", "| closed_by | n | Сумма | Средний | Avg hold |", "|-----------|---|-------|---------|----------|"]
        for cb in sorted(by_closed_w.keys(), key=lambda k: -len(by_closed_w[k])):
            L = by_closed_w[cb]
            s = sum(r["pnl_usd"] for r in L)
            h = sum(r.get("hold_seconds") or 0 for r in L) / len(L) / 60
            lines.append(f"| {cb} | {len(L)} | ${s:.2f} | ${s/len(L):.2f} | {h:.1f}m |")

        by_score_w = defaultdict(list)
        for t in winners:
            sc = int(_score(t) // 10) * 10
            by_score_w[sc].append(t)
        lines += ["", "### 2.3 По score при входе", "", "| Score | n | Сумма | Avg | WR |", "|-------|---|-------|-----|-----|"]
        for sc in sorted(by_score_w.keys()):
            L = by_score_w[sc]
            s = sum(r["pnl_usd"] for r in L)
            lines.append(f"| {sc}-{sc+9} | {len(L)} | ${s:.2f} | ${s/len(L):.2f} | 100% |")

        rsi_w = [t.get("rsi_at_entry") for t in winners if t.get("rsi_at_entry") is not None]
        if rsi_w:
            lines += ["", f"**Средний RSI при входе (прибыли):** {sum(rsi_w)/len(rsi_w):.1f}", ""]

        by_sym_w = defaultdict(list)
        for t in winners:
            by_sym_w[t["symbol"]].append(t)
        lines += ["### 2.4 По символу", "", "| Symbol | n | Сумма | Avg |", "|--------|---|-------|-----|"]
        for sym in sorted(by_sym_w.keys(), key=lambda s: -sum(r["pnl_usd"] for r in by_sym_w[s])):
            L = by_sym_w[sym]
            s = sum(r["pnl_usd"] for r in L)
            lines.append(f"| {sym} | {len(L)} | ${s:.2f} | ${s/len(L):.2f} |")

        # Общий паттерн: сравнение wins vs losses
        lines += [
            "",
            "### 2.5 Общий паттерн прибыльных сделок",
            "",
        ]
        avg_score_w = sum(_score(t) for t in winners) / len(winners)
        avg_rsi_w = sum(t.get("rsi_at_entry") or 0 for t in winners) / len(winners)
        if losers:
            avg_score_l = sum(_score(t) for t in losers) / len(losers)
            avg_rsi_l = sum(t.get("rsi_at_entry") or 0 for t in losers) / len(losers)
            lines += [
                "| Метрика | Прибыли | Убытки | Разница |",
                "|---------|---------|--------|---------|",
                f"| Avg Score | {avg_score_w:.0f} | {avg_score_l:.0f} | {avg_score_w - avg_score_l:+.0f} |",
                f"| Avg RSI | {avg_rsi_w:.1f} | {avg_rsi_l:.1f} | {avg_rsi_w - avg_rsi_l:+.1f} |",
                f"| Avg Hold | {avg_hold_w/60:.1f}m | {avg_hold_l/60:.1f}m | {(avg_hold_w - avg_hold_l)/60:+.1f}m |",
                "",
            ]
        lines.append("")
    else:
        lines += ["Нет прибыльных сделок.", ""]

    # === PnL ПО ЧАСАМ ===
    lines += ["---", "", "## 3. PnL по часам (MSK, время входа)", ""]

    by_hour = defaultdict(lambda: {"pnl": 0, "n": 0, "wins": 0, "losses": 0})
    for t in trades:
        h = hour_from_ts(t.get("entry_time"), args.tz)
        if h is None:
            continue
        pnl = t.get("pnl_usd") or 0
        by_hour[h]["pnl"] += pnl
        by_hour[h]["n"] += 1
        if pnl > 0:
            by_hour[h]["wins"] += 1
        elif pnl < 0:
            by_hour[h]["losses"] += 1

    lines += ["| Час (MSK) | n | WR | PnL |", "|-----------|---|-----|-----|"]
    for h in sorted(by_hour.keys()):
        d = by_hour[h]
        wr_h = d["wins"] / d["n"] * 100 if d["n"] else 0
        lines.append(f"| {h:02d}:00 | {d['n']} | {wr_h:.0f}% | ${d['pnl']:+.2f} |")

    if by_hour:
        best_h = max(by_hour.keys(), key=lambda x: by_hour[x]["pnl"])
        worst_h = min(by_hour.keys(), key=lambda x: by_hour[x]["pnl"])
        lines += [
            "",
            f"**Самый прибыльный час:** {best_h:02d}:00 MSK — PnL ${by_hour[best_h]['pnl']:.2f}, n={by_hour[best_h]['n']}",
            f"**Самый убыточный час:** {worst_h:02d}:00 MSK — PnL ${by_hour[worst_h]['pnl']:.2f}, n={by_hour[worst_h]['n']}",
            "",
        ]

    # === ВЫВОДЫ ===
    lines += [
        "---",
        "",
        "## 4. Выводы и рекомендации",
        "",
    ]

    if winners and losers:
        avg_win_abs = sum(t["pnl_usd"] for t in winners) / len(winners)
        avg_loss_abs = sum(abs(t["pnl_usd"]) for t in losers) / len(losers)
        ratio = avg_win_abs / avg_loss_abs
        lines += [
            f"- **Соотношение avg win / avg loss:** {ratio:.2f} (при WR {wr:.1f}% нужно >1 для прибыли)",
            "",
        ]
        if ratio < 1:
            lines += [
                "- [!] Средняя прибыль меньше среднего убытка — комиссии и размер SL съедают выигрыш.",
                "- Рекомендация: увеличить TP или уменьшить SL, либо повысить min_score для фильтрации.",
                "",
            ]

    lines += ["*Сгенерировано: `python -m scripts.analyze_period`*", ""]
    return "\n".join(lines)


def main():
    args = parse_args()
    report = run_analysis(args)
    if report.startswith("БД") or report.startswith("Нет сделок"):
        print(report)
        return 1

    # Avoid UnicodeEncodeError on Windows console
    try:
        print(report)
    except UnicodeEncodeError:
        print(report.encode("utf-8", errors="replace").decode("utf-8"))

    out = args.output or (PROJECT_ROOT / "docs" / "PERIOD_ANALYSIS.md")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"\nОтчёт сохранён: {out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
