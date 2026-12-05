"""Analyze first 5 consecutive losses: extract trade data and multi-TF trend at entry.

1. Query logs/trades.db for closed aggr trades, ordered by exit_time
2. Find FIRST occurrence of 5 consecutive losses (pnl_usd < 0)
3. For those 5 trades: extract id, symbol, side, entry_price, exit_price, pnl_usd,
   hold_seconds, closed_by, signal_strength, rsi_at_entry, entry_time, exit_time
4. For each trade: compute 1m, 5m, 15m, 1h trend at entry_time using klines + EMA9/EMA21
5. Output summary with alignment info (trade direction vs each TF)
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from bybit_bot.indicators import calc_ema
from bybit_bot.market_data import get_klines

DB_PATH = Path("logs/trades.db")

# Bybit interval strings and their ms
INTERVALS = {
    "1m": ("1", 60_000),
    "5m": ("5", 300_000),
    "15m": ("15", 900_000),
    "1h": ("60", 3_600_000),
}


def _get_trend_from_ema(df, ema_fast: int = 9, ema_slow: int = 21) -> str:
    """Trend: close > ema_f and ema_f > ema_s = up; close < ema_f and ema_f < ema_s = down; else flat."""
    if len(df) < ema_slow:
        return "flat"
    ema_f = calc_ema(df, ema_fast)
    ema_s = calc_ema(df, ema_slow)
    close = df["close"].iloc[-1]
    ef = ema_f.iloc[-1]
    es = ema_s.iloc[-1]
    if close > ef and ef > es:
        return "up"
    if close < ef and ef < es:
        return "down"
    return "flat"


def _get_trend_at_time(symbol: str, entry_time: float, interval_key: str) -> str:
    """Fetch klines that include entry_time and compute EMA trend. entry_time is Unix seconds."""
    interval_str, interval_ms = INTERVALS[interval_key]
    entry_ms = int(entry_time * 1000)
    # Candle containing entry: start <= entry < start + interval_ms
    # Fetch 50 candles ending at entry_time + buffer
    end_ms = entry_ms + interval_ms
    start_ms = entry_ms - 50 * interval_ms
    try:
        df = get_klines(
            symbol,
            interval=interval_str,
            limit=100,
            start_time=start_ms,
            end_time=end_ms,
        )
    except Exception:
        return "error"
    if df.empty or len(df) < 21:
        return "insufficient"
    # Find candle that contains entry_time: start <= entry < start + interval_ms
    df = df.sort_values("timestamp").reset_index(drop=True)
    # Work in ms to avoid tz issues (Bybit returns ms, df may be tz-naive)
    df["ts_ms"] = df["timestamp"].astype("int64") // 10**6  # ns to ms
    mask = (df["ts_ms"] <= entry_ms) & (df["ts_ms"] + interval_ms > entry_ms)
    candidates = df[mask]
    if len(candidates) == 0:
        # Fallback: last candle with timestamp <= entry (most recent closed)
        before = df[df["ts_ms"] <= entry_ms]
        if before.empty:
            return "no_candle"
        last_idx = before.index[-1]
    else:
        last_idx = candidates.index[-1]
    # Use df up to and including that candle for EMA
    df_slice = df.loc[:last_idx]
    if len(df_slice) < 21:
        return "insufficient"
    return _get_trend_from_ema(df_slice)


def _align(trade_side: str, tf_trend: str) -> str:
    """Return 'aligned' or 'counter' or 'flat' (TF flat)."""
    if tf_trend == "flat":
        return "flat"
    if (trade_side == "Buy" and tf_trend == "up") or (trade_side == "Sell" and tf_trend == "down"):
        return "aligned"
    return "counter"


def run() -> None:
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, pnl_usd,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
           ORDER BY exit_time ASC"""
    ).fetchall()
    conn.close()

    # Find first 5 consecutive losses
    streak: list[sqlite3.Row] = []
    for r in rows:
        if r["pnl_usd"] < 0:
            streak.append(r)
            if len(streak) >= 5:
                break
        else:
            streak = []

    if len(streak) < 5:
        print(f"No 5 consecutive losses found. Max streak: {len(streak)}")
        return

    trades = streak[:5]

    # Fetch trends for each trade
    results = []
    for t in trades:
        entry_time = float(t["entry_time"])
        m1 = _get_trend_at_time(t["symbol"], entry_time, "1m")
        m5 = _get_trend_at_time(t["symbol"], entry_time, "5m")
        htf = _get_trend_at_time(t["symbol"], entry_time, "15m")
        h1 = _get_trend_at_time(t["symbol"], entry_time, "1h")

        entry_dt = datetime.fromtimestamp(entry_time, tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )

        results.append({
            "id": t["id"],
            "symbol": t["symbol"],
            "side": t["side"],
            "entry_price": t["entry_price"],
            "exit_price": t["exit_price"],
            "pnl_usd": t["pnl_usd"],
            "hold_seconds": t["hold_seconds"],
            "closed_by": t["closed_by"],
            "signal_strength": t["signal_strength"],
            "rsi_at_entry": t["rsi_at_entry"],
            "entry_time": entry_dt,
            "exit_time": datetime.fromtimestamp(float(t["exit_time"]), tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            ),
            "m1": m1,
            "m5": m5,
            "htf": htf,
            "h1": h1,
        })

    # Build output
    lines = [
        "=" * 80,
        "FIRST 5 CONSECUTIVE LOSSES — Multi-TF Trend Analysis at Entry",
        "=" * 80,
        "",
        "Trade IDs: " + ", ".join(str(r["id"]) for r in results),
        "",
        "---",
        "",
    ]

    for i, r in enumerate(results, 1):
        m1_a = _align(r["side"], r["m1"])
        m5_a = _align(r["side"], r["m5"])
        htf_a = _align(r["side"], r["htf"])
        h1_a = _align(r["side"], r["h1"])

        lines.extend([
            f"Trade {i} (id={r['id']})",
            f"  Symbol:      {r['symbol']}  Side: {r['side']}  PnL: ${r['pnl_usd']:.4f}",
            f"  Entry time:  {r['entry_time']}",
            f"  Hold:        {r['hold_seconds']:.0f}s  |  closed_by: {r['closed_by']}",
            f"  Score:       {r['signal_strength']*100:.0f}  |  RSI: {r['rsi_at_entry']:.1f}",
            "",
            "  TF trends at entry:",
            f"    1m:   {r['m1']:8}  ->  {m1_a}",
            f"    5m:   {r['m5']:8}  ->  {m5_a}",
            f"    15m:  {r['htf']:8}  ->  {htf_a}",
            f"    1h:   {r['h1']:8}  ->  {h1_a}",
            "",
        ])

    # Summary table
    lines.extend([
        "---",
        "",
        "SUMMARY TABLE",
        "",
        "| # | Symbol | Side | PnL ($) | Entry (UTC) | m1 | m5 | htf(15m) | h1 | m1_align | m5_align | htf_align | h1_align |",
        "|---|--------|------|---------|-------------|-----|-----|----------|-----|----------|----------|-----------|----------|",
    ])

    for i, r in enumerate(results, 1):
        m1_a = _align(r["side"], r["m1"])
        m5_a = _align(r["side"], r["m5"])
        htf_a = _align(r["side"], r["htf"])
        h1_a = _align(r["side"], r["h1"])
        lines.append(
            f"| {i} | {r['symbol']} | {r['side']} | {r['pnl_usd']:.4f} | {r['entry_time']} | "
            f"{r['m1']} | {r['m5']} | {r['htf']} | {r['h1']} | {m1_a} | {m5_a} | {htf_a} | {h1_a} |"
        )

    # Alignment stats
    aligned_counts = {"m1": 0, "m5": 0, "htf": 0, "h1": 0}
    counter_counts = {"m1": 0, "m5": 0, "htf": 0, "h1": 0}
    for r in results:
        for k in ("m1", "m5", "htf", "h1"):
            a = _align(r["side"], r[k])
            if a == "aligned":
                aligned_counts[k] += 1
            elif a == "counter":
                counter_counts[k] += 1

    lines.extend([
        "",
        "---",
        "",
        "ALIGNMENT SUMMARY (of 5 trades)",
        "",
        "| TF   | Aligned | Counter | Flat/Other |",
        "|------|---------|---------|------------|",
    ])
    for k, label in [("m1", "1m"), ("m5", "5m"), ("htf", "15m"), ("h1", "1h")]:
        flat = 5 - aligned_counts[k] - counter_counts[k]
        lines.append(f"| {label:4} | {aligned_counts[k]:7} | {counter_counts[k]:7} | {flat:10} |")

    lines.extend([
        "",
        "=" * 80,
    ])

    out = "\n".join(lines)
    print(out)


if __name__ == "__main__":
    run()
