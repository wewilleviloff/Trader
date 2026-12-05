"""Analyze trades in a session: yesterday 21:00 MSK - today 12:00 MSK."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

from bybit_bot.config import cfg
from bybit_bot.indicators import calc_ema

DB_PATH = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "klines"
MSK = timezone(timedelta(hours=3))


def _get_trend_from_parquet(symbol: str, entry_time: float, interval: str, ema_fast: int, ema_slow: int) -> str:
    """Return 'up', 'down', 'flat' from parquet klines at entry_time."""
    entry_ms = int(entry_time * 1000)
    iv_ms = {"1": 60_000, "5": 300_000, "15": 900_000, "60": 3_600_000}[interval]
    path = DATA_DIR / symbol / f"{interval}.parquet"
    if not path.exists():
        return "no_data"
    try:
        import pandas as pd
        df = pd.read_parquet(path)
        if "timestamp" not in df.columns or df.empty:
            return "no_data"
        ts = pd.to_numeric(df["timestamp"], errors="coerce")
        mask = ts + iv_ms <= entry_ms
        sub = df[mask].tail(60)
        if len(sub) < ema_slow:
            return "insufficient"
        sub = sub.sort_values("timestamp").reset_index(drop=True)
        ema_f = calc_ema(sub, ema_fast)
        ema_s = calc_ema(sub, ema_slow)
        close = sub["close"].iloc[-1]
        ef, es = ema_f.iloc[-1], ema_s.iloc[-1]
        if close > ef and ef > es:
            return "up"
        if close < ef and ef < es:
            return "down"
        return "flat"
    except Exception:
        return "error"


def main() -> None:
    # Yesterday 21:00 MSK -> Today 12:00 MSK
    start_msk = datetime(2026, 3, 4, 21, 0, 0, tzinfo=MSK)
    end_msk = datetime(2026, 3, 5, 12, 0, 0, tzinfo=MSK)
    ts_start = start_msk.timestamp()
    ts_end = end_msk.timestamp()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
             AND entry_time >= ? AND entry_time <= ?
           ORDER BY entry_time ASC""",
        (ts_start, ts_end),
    ).fetchall()
    conn.close()

    if not rows:
        print(f"No trades found 4 Mar 21:00 - 5 Mar 12:00 MSK")
        return

    wins = [r for r in rows if r["pnl_usd"] > 0]
    losses = [r for r in rows if r["pnl_usd"] <= 0]

    # By closed_by
    by_cb: dict[str, list] = {}
    for r in rows:
        cb = r["closed_by"] or "?"
        by_cb.setdefault(cb, []).append(r)

    # TP / SL / BE (BE = aggr_SL when we pulled to BE, indistinguishable; exchange_sl_tp can be TP or SL)
    tp_count = sum(1 for r in rows if r["closed_by"] == "aggr_TP")
    sl_count = sum(1 for r in rows if r["closed_by"] == "aggr_SL")
    exchange_count = sum(1 for r in rows if r["closed_by"] == "exchange_sl_tp")
    exchange_tp = sum(1 for r in rows if r["closed_by"] == "exchange_sl_tp" and r["pnl_usd"] > 0)
    exchange_sl = sum(1 for r in rows if r["closed_by"] == "exchange_sl_tp" and r["pnl_usd"] <= 0)
    early = [r for r in rows if r["closed_by"] in ("aggr_TIMEOUT", "aggr_STALE_T1", "aggr_STALE_T2", "aggr_STALE_T3")]

    print("=" * 70)
    print("АНАЛИЗ СДЕЛОК: 4 марта 21:00 — 5 марта 12:00 МСК")
    print("=" * 70)
    print()
    print("ОБЩАЯ СТАТИСТИКА")
    print("-" * 40)
    print(f"Всего сделок:     {len(rows)}")
    print(f"Прибыльных:       {len(wins)}")
    print(f"Убыточных:        {len(losses)}")
    print(f"Win Rate:         {len(wins)/len(rows)*100:.1f}%")
    print(f"Суммарный PnL:    ${sum(r['pnl_usd'] for r in rows):.2f}")
    print()
    print("ПО ПРИЧИНЕ ЗАКРЫТИЯ (closed_by)")
    print("-" * 40)
    print(f"TP (aggr_TP):           {tp_count}")
    print(f"SL (aggr_SL):           {sl_count}  (в т.ч. после BE)")
    print(f"Биржа (exchange_sl_tp): {exchange_count}  (TP: {exchange_tp}, SL: {exchange_sl})")
    print(f"Ранний выход (T1/T2/T3/TIMEOUT): {len(early)}")
    for cb, sub in sorted(by_cb.items(), key=lambda x: -len(x[1])):
        pnl = sum(r["pnl_usd"] for r in sub)
        print(f"  {cb}: n={len(sub)} PnL=${pnl:.2f}")
    print()

    # By symbol
    by_sym: dict[str, list] = {}
    for r in rows:
        by_sym.setdefault(r["symbol"], []).append(r)
    print("ПО ПАРАМ (прибыль/убыток)")
    print("-" * 40)
    for sym in sorted(by_sym.keys()):
        sub = by_sym[sym]
        pnl = sum(r["pnl_usd"] for r in sub)
        w = sum(1 for r in sub if r["pnl_usd"] > 0)
        print(f"  {sym:15} n={len(sub)} WR={w}/{len(sub)} PnL=${pnl:+.2f}")
    print()

    # Losing trades detail
    print("=" * 70)
    print("ДЕТАЛЬНЫЙ АНАЛИЗ УБЫТОЧНЫХ СДЕЛОК")
    print("=" * 70)

    def rsi_zone(rsi: float | None) -> str:
        if rsi is None:
            return "?"
        if rsi < 30:
            return "OVERSOLD (<30)"
        if rsi < 40:
            return "30-40"
        if rsi < 50:
            return "40-50"
        if rsi < 55:
            return "50-55 (dead Buy)"
        if rsi < 60:
            return "55-60"
        if rsi < 65:
            return "60-65 (dead Sell)"
        if rsi < 70:
            return "65-70"
        return "OVERBOUGHT (>70)"

    for r in losses:
        et = datetime.fromtimestamp(r["entry_time"], tz=MSK).strftime("%H:%M:%S") if r["entry_time"] else "?"
        xt = datetime.fromtimestamp(r["exit_time"], tz=MSK).strftime("%H:%M:%S") if r["exit_time"] else "?"
        held = r["hold_seconds"] / 60 if r["hold_seconds"] else 0
        score = int(r["signal_strength"] * 100) if r["signal_strength"] else 0
        rsi = r["rsi_at_entry"] or 0
        zone = rsi_zone(r["rsi_at_entry"])
        # Counter-trend: Buy vs down TF, Sell vs up TF
        t5 = _get_trend_from_parquet(r["symbol"], r["entry_time"], "5", cfg.aggr_5m_ema_fast, cfg.aggr_5m_ema_slow)
        t15 = _get_trend_from_parquet(r["symbol"], r["entry_time"], "15", cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
        t1h = _get_trend_from_parquet(r["symbol"], r["entry_time"], "60", 9, 21)
        ct_5 = (r["side"] == "Buy" and t5 == "down") or (r["side"] == "Sell" and t5 == "up")
        ct_15 = (r["side"] == "Buy" and t15 == "down") or (r["side"] == "Sell" and t15 == "up")
        ct_1h = (r["side"] == "Buy" and t1h == "down") or (r["side"] == "Sell" and t1h == "up")
        ct_str = []
        if ct_5:
            ct_str.append("5m")
        if ct_15:
            ct_str.append("15m")
        if ct_1h:
            ct_str.append("1h")
        counter_trend = "ДА (" + ", ".join(ct_str) + ")" if ct_str else "нет"
        print()
        print(f"  #{r['id']} {r['symbol']} {r['side']} | PnL ${r['pnl_usd']:.2f} | {et} -> {xt} | held {held:.1f}m")
        print(f"    closed_by: {r['closed_by']}")
        print(f"    Score: {score} | RSI: {rsi:.1f} ({zone})")
        print(f"    Тренды: 5m={t5} 15m={t15} 1h={t1h} | Контртренд: {counter_trend}")
        print(f"    entry: {r['entry_price']:.4f} -> exit: {r['exit_price']:.4f}")

    # RSI distribution for losses
    print()
    print("РАСПРЕДЕЛЕНИЕ RSI (убыточные)")
    zones: dict[str, int] = {}
    for r in losses:
        z = rsi_zone(r["rsi_at_entry"])
        zones[z] = zones.get(z, 0) + 1
    for z, n in sorted(zones.items(), key=lambda x: -x[1]):
        print(f"  {z}: {n}")

    # Score distribution for losses
    print()
    print("РАСПРЕДЕЛЕНИЕ SCORE (убыточные)")
    score_brackets: dict[str, int] = {}
    for r in losses:
        s = int(r["signal_strength"] * 100) if r["signal_strength"] else 0
        if s < 70:
            b = "<70"
        elif s < 80:
            b = "70-80"
        elif s < 90:
            b = "80-90"
        else:
            b = "90+"
        score_brackets[b] = score_brackets.get(b, 0) + 1
    for b, n in sorted(score_brackets.items(), key=lambda x: -x[1]):
        print(f"  {b}: {n}")

    # Counter-trend summary (recompute for losses)
    ct_count = 0
    for r in losses:
        t5 = _get_trend_from_parquet(r["symbol"], r["entry_time"], "5", cfg.aggr_5m_ema_fast, cfg.aggr_5m_ema_slow)
        t15 = _get_trend_from_parquet(r["symbol"], r["entry_time"], "15", cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
        t1h = _get_trend_from_parquet(r["symbol"], r["entry_time"], "60", 9, 21)
        if (r["side"] == "Buy" and (t5 == "down" or t15 == "down" or t1h == "down")) or (
            r["side"] == "Sell" and (t5 == "up" or t15 == "up" or t1h == "up")
        ):
            ct_count += 1
    print()
    print("КОНТРТРЕНД (убыточные)")
    print(f"  С контртрендом на 5m/15m/1h: {ct_count} из {len(losses)}")

    print()
    print("=" * 70)


if __name__ == "__main__":
    main()
