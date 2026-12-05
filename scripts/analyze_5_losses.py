"""Analyze 5 consecutive losses (~ -6 USD total)."""
import sqlite3
from datetime import datetime
from pathlib import Path
from collections import defaultdict

DB_PATH = Path("logs/trades.db")

def main():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("""
        SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
               hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
               entry_time, exit_time, trend_direction
        FROM trades
        WHERE status='closed' AND (trend_direction LIKE 'aggr%%' OR trend_direction='')
        ORDER BY exit_time ASC
    """)
    rows = cur.fetchall()

    # Find FIRST streak of 5+ consecutive losses
    streak = []
    for r in rows:
        if r["pnl_usd"] < 0:
            streak.append(r)
            if len(streak) >= 5:
                break
        else:
            streak = []

    if len(streak) < 5:
        print("No 5 consecutive losses found.")
        conn.close()
        return

    trades = streak[:5]
    total_loss = sum(t["pnl_usd"] for t in trades)

    print("=" * 85)
    print("АНАЛИЗ: 5 УБЫТКОВ ПОДРЯД (сумма ~ -6 USD)")
    print("=" * 85)
    print(f"\nСуммарный убыток: ${total_loss:.2f}")
    print(f"Период: {datetime.fromtimestamp(trades[0]['exit_time'])} — {datetime.fromtimestamp(trades[-1]['exit_time'])}")
    print()

    # 1. Детали каждой сделки
    print("-" * 85)
    print("1. ДЕТАЛИ СДЕЛОК")
    print("-" * 85)
    for i, r in enumerate(trades, 1):
        et = datetime.fromtimestamp(r["exit_time"]).strftime("%Y-%m-%d %H:%M:%S")
        ent = datetime.fromtimestamp(r["entry_time"]).strftime("%H:%M:%S")
        score = (r["signal_strength"] or 0) * 100
        rsi = r["rsi_at_entry"] or 0
        hold_m = (r["hold_seconds"] or 0) / 60
        pnl_pct = (r["pnl_pct"] or 0)
        print(f"\n  #{i} id={r['id']} | {r['symbol']} {r['side']}")
        print(f"     PnL: ${r['pnl_usd']:+.2f} ({pnl_pct:+.2f}%) | hold: {hold_m:.1f}m | closed_by: {r['closed_by']}")
        print(f"     Score: {score:.0f} | RSI: {rsi:.1f} | entry {ent} -> exit {et}")
        print(f"     entry_p: {r['entry_price']:.4f} -> exit_p: {r['exit_price']:.4f}")

    # 2. По символам
    print("\n" + "-" * 85)
    print("2. РАСПРЕДЕЛЕНИЕ ПО СИМВОЛАМ")
    print("-" * 85)
    by_sym = defaultdict(list)
    for r in trades:
        by_sym[r["symbol"]].append(r)
    for sym, L in sorted(by_sym.items()):
        total = sum(x["pnl_usd"] for x in L)
        sides = [x["side"] for x in L]
        print(f"  {sym}: n={len(L)} | loss=${total:.2f} | sides: {sides}")

    # 3. По closed_by
    print("\n" + "-" * 85)
    print("3. ПРИЧИНА ЗАКРЫТИЯ (closed_by)")
    print("-" * 85)
    by_cb = defaultdict(list)
    for r in trades:
        by_cb[r["closed_by"]].append(r)
    for cb, L in sorted(by_cb.items()):
        total = sum(x["pnl_usd"] for x in L)
        print(f"  {cb}: n={len(L)} | loss=${total:.2f}")

    # 4. По стороне (Buy/Sell)
    print("\n" + "-" * 85)
    print("4. ПО СТОРОНЕ")
    print("-" * 85)
    buy_n = sum(1 for r in trades if r["side"] == "Buy")
    sell_n = len(trades) - buy_n
    buy_loss = sum(r["pnl_usd"] for r in trades if r["side"] == "Buy")
    sell_loss = sum(r["pnl_usd"] for r in trades if r["side"] == "Sell")
    print(f"  Buy:  n={buy_n} | loss=${buy_loss:.2f}")
    print(f"  Sell: n={sell_n} | loss=${sell_loss:.2f}")

    # 5. Временной интервал
    print("\n" + "-" * 85)
    print("5. ВРЕМЕННОЙ ИНТЕРВАЛ")
    print("-" * 85)
    first_exit = trades[0]["exit_time"]
    last_exit = trades[-1]["exit_time"]
    span_min = (last_exit - first_exit) / 60
    print(f"  От первой до последней сделки: {span_min:.1f} минут")
    print(f"  Часы (локально): {datetime.fromtimestamp(first_exit).strftime('%H:%M')} — {datetime.fromtimestamp(last_exit).strftime('%H:%M')}")

    # 6. Выводы и рекомендации
    print("\n" + "=" * 85)
    print("6. ВЫВОДЫ")
    print("=" * 85)
    print("""
  • Все 5 сделок — Buy (лонг). Рынок шёл вниз — серия лонгов в нисходящем тренде.
  • closed_by = exchange_sl_tp — сработал стоп на бирже (SL hit).
  • Короткие hold (0.1m–10.7m) — стопы срабатывали быстро.
  • Score 105–140 — сигналы были сильными, но тренд был против.
  • RSI 45–49 — нейтральная зона, не перепроданность.

  Рекомендации:
  • Усилить 1H/15m фильтр: не открывать Buy, если 1H тренд вниз.
  • Circuit breaker: после 2–3 SL подряд — пауза или повышение min_score.
  • Проверить, не было ли chop (боковик) — ADX/ATR фильтр.
""")
    conn.close()

if __name__ == "__main__":
    main()
