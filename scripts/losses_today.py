"""
Анализ убытков за сегодня — причины, общие паттерны, рекомендации.
"""
import sqlite3
from pathlib import Path
from collections import defaultdict

DB_PATH = Path(__file__).resolve().parents[1] / "logs" / "trades.db"


def main():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("""
        SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
               hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
               entry_time, exit_time
        FROM trades
        WHERE status='closed' AND (trend_direction LIKE 'aggr%%' OR trend_direction='')
          AND date(exit_time) = date('now', 'localtime')
        ORDER BY exit_time ASC
    """)
    rows = cur.fetchall()

    wins = [r for r in rows if r["pnl_usd"] >= 0]
    losses = [r for r in rows if r["pnl_usd"] < 0]

    print("=" * 70)
    print("АНАЛИЗ УБЫТКОВ ЗА СЕГОДНЯ")
    print("=" * 70)
    print(f"\nВсего сделок: {len(rows)} | Прибыльных: {len(wins)} | Убыточных: {len(losses)}")
    if rows:
        net = sum(r["pnl_usd"] for r in rows)
        gross_p = sum(r["pnl_usd"] for r in wins)
        gross_l = sum(r["pnl_usd"] for r in losses)
        print(f"Net PnL: ${net:.2f} | Gross profit: ${gross_p:.2f} | Gross loss: ${gross_l:.2f}")
        if len(rows) > 0:
            wr = 100 * len(wins) / len(rows)
            print(f"Win Rate: {wr:.1f}%")

    if not losses:
        print("\nНет убыточных сделок за сегодня.")
        conn.close()
        return

    # 1. По closed_by
    print("\n" + "-" * 70)
    print("1. ПРИЧИНА ЗАКРЫТИЯ (closed_by)")
    print("-" * 70)
    by_cb = defaultdict(list)
    for r in losses:
        by_cb[r["closed_by"] or "unknown"].append(r)
    for cb in sorted(by_cb.keys(), key=lambda k: -len(by_cb[k])):
        L = by_cb[cb]
        pnl = sum(r["pnl_usd"] for r in L)
        hold_avg = sum(r["hold_seconds"] for r in L) / len(L) / 60
        print(f"  {cb}: n={len(L)} PnL=${pnl:.2f} avg_hold={hold_avg:.1f}m")

    # 2. По символу
    print("\n" + "-" * 70)
    print("2. ПО СИМВОЛУ")
    print("-" * 70)
    by_sym = defaultdict(list)
    for r in losses:
        by_sym[r["symbol"]].append(r)
    for s in sorted(by_sym.keys(), key=lambda k: -len(by_sym[k])):
        L = by_sym[s]
        pnl = sum(r["pnl_usd"] for r in L)
        cb_counts = defaultdict(int)
        for r in L:
            cb_counts[r["closed_by"]] += 1
        cb_str = ", ".join(f"{k}:{v}" for k, v in sorted(cb_counts.items(), key=lambda x: -x[1]))
        print(f"  {s}: n={len(L)} PnL=${pnl:.2f} | {cb_str}")

    # 3. По side
    print("\n" + "-" * 70)
    print("3. ПО НАПРАВЛЕНИЮ (Buy/Sell)")
    print("-" * 70)
    by_side = defaultdict(list)
    for r in losses:
        by_side[r["side"]].append(r)
    for s in sorted(by_side.keys()):
        L = by_side[s]
        pnl = sum(r["pnl_usd"] for r in L)
        print(f"  {s}: n={len(L)} PnL=${pnl:.2f}")

    # 4. BE-moved losses (малый убыток около комиссии — возможно BE сдвинули и выбило)
    TAKER_FEE = 0.00055
    fee_approx = 80 * 5 * 2 * TAKER_FEE  # position * leverage * 2 (open+close) * fee
    be_candidates = [r for r in losses if -0.5 <= r["pnl_usd"] <= 0 and r["closed_by"] == "exchange_sl_tp"]
    print("\n" + "-" * 70)
    print("4. BE-MOVED КАНДИДАТЫ (убыток 0..-0.5$, exchange_sl_tp — возможно BE выбило)")
    print("-" * 70)
    print(f"  Таких: {len(be_candidates)} из {len(losses)} ({100*len(be_candidates)/len(losses):.0f}%)")
    if be_candidates:
        for r in be_candidates[:8]:
            hold = r["hold_seconds"] / 60
            print(f"    {r['symbol']} {r['side']} PnL=${r['pnl_usd']:.2f} hold={hold:.1f}m")

    # 5. Hold time buckets
    print("\n" + "-" * 70)
    print("5. ВРЕМЯ В ПОЗИЦИИ (убытки)")
    print("-" * 70)
    buckets = [(0, 2), (2, 5), (5, 10), (10, 15), (15, 30), (30, 60), (60, 999)]
    for lo, hi in buckets:
        L = [r for r in losses if lo * 60 <= r["hold_seconds"] < hi * 60]
        if L:
            pnl = sum(r["pnl_usd"] for r in L)
            label = f"{lo}-{hi}m" if hi < 999 else f"{lo}m+"
            print(f"  {label}: n={len(L)} PnL=${pnl:.2f}")

    # 6. Score / RSI
    print("\n" + "-" * 70)
    print("6. SCORE И RSI ПРИ ВХОДЕ (убытки)")
    print("-" * 70)
    scores = [r["signal_strength"] * 100 for r in losses if r["signal_strength"]]
    rsis = [r["rsi_at_entry"] for r in losses if r["rsi_at_entry"] is not None]
    if scores:
        print(f"  Avg score: {sum(scores)/len(scores):.0f} (min={min(scores):.0f} max={max(scores):.0f})")
    if rsis:
        print(f"  Avg RSI: {sum(rsis)/len(rsis):.1f} (min={min(rsis):.1f} max={max(rsis):.1f})")

    # 7. Детали
    print("\n" + "-" * 70)
    print("7. ДЕТАЛИ УБЫТОЧНЫХ СДЕЛОК")
    print("-" * 70)
    for r in losses:
        hold = r["hold_seconds"] / 60
        score = (r["signal_strength"] or 0) * 100
        rsi = r["rsi_at_entry"] or 0
        atr = r["atr_at_entry"] or 0
        atr_pct = atr / r["entry_price"] * 100 if atr else 0
        print(f"  {r['symbol']} {r['side']} PnL=${r['pnl_usd']:.2f} hold={hold:.1f}m score={score:.0f} RSI={rsi:.1f} ATR%={atr_pct:.3f} {r['closed_by']}")

    # 8. Рекомендации
    print("\n" + "=" * 70)
    print("8. ВЫВОДЫ И РЕКОМЕНДАЦИИ")
    print("=" * 70)

    ex_sl = len([r for r in losses if r["closed_by"] == "exchange_sl_tp"])
    aggr_sl = len([r for r in losses if r["closed_by"] == "aggr_SL"])
    if ex_sl > aggr_sl:
        print(f"\n  • Exchange SL доминирует ({ex_sl} vs {aggr_sl} bot SL).")
        print("    Слишком много убытков по SL на бирже — бот не успевает мониторить.")
        print("    Рекомендация: расширить SL (aggr_sl_atr_mult 1.9→2.2) или снизить частоту входа.")

    if be_candidates:
        print(f"\n  • {len(be_candidates)} убытков (BE-кандидаты) — цена выбила SL после переноса в BE.")
        print("    Рекомендация: расширить порог BE (aggr_trail_be_atr_mult 0.5→0.65).")

    quick = [r for r in losses if r["hold_seconds"] < 3 * 60]
    if quick:
        print(f"\n  • {len(quick)} убытков за <3 мин — скорее всего шум 1m.")
        print("    Рекомендация: использовать 5m ATR для SL или фильтр chop на 5m.")

    by_sym_loss = {s: sum(r["pnl_usd"] for r in L) for s, L in by_sym.items()}
    worst = min(by_sym_loss.items(), key=lambda x: x[1])
    if worst[1] < -2:
        print(f"\n  • Худший символ по убыткам: {worst[0]} (${worst[1]:.2f}).")
        print(f"    Рекомендация: снизить размер позиции или min_score для {worst[0]}.")

    conn.close()


if __name__ == "__main__":
    main()
