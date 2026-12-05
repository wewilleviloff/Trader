"""Backtest past trades against current entry rules.

Modes:
- --score-only: Score + RSI only (fast, no API)
- --full: Gate + Score + RSI (uses API for 5m/15m)
- --all-filters: ALL filters: chop, strong candle, surge, ATR exhaustion,
  whale, gate, impulse, session, score, RSI (full simulation, slower)
"""
from __future__ import annotations

import datetime as _dt
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

from bybit_bot.config import cfg
from bybit_bot.indicators import add_all_indicators, calc_ema, detect_chop
from bybit_bot.market_data import get_klines

DB_PATH = Path("logs/trades.db")
MIN_SCORE_ALIGNED = cfg.aggr_min_score_aligned
MIN_SCORE_ADVERSE = cfg.aggr_min_score_adverse
PER_SYM_OVERRIDE = cfg.aggr_min_score_per_symbol


def _get_trend_at_time(
    symbol: str,
    entry_time: float,
    interval: str,
    ema_fast: int,
    ema_slow: int,
) -> str:
    """Return 'up', 'down', or 'flat' based on EMA at entry_time."""
    entry_ms = int(entry_time * 1000)
    interval_ms = {"1": 60_000, "5": 300_000, "15": 900_000, "60": 3_600_000}[interval]
    end_ms = entry_ms + interval_ms
    start_ms = entry_ms - 50 * interval_ms
    try:
        df = get_klines(symbol, interval=interval, limit=100, start_time=start_ms, end_time=end_ms)
    except Exception:
        return "error"
    if df.empty or len(df) < ema_slow:
        return "insufficient"
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["ts_ms"] = (df["timestamp"].astype("int64") // 1_000_000).astype("int64")
    before = df[df["ts_ms"] <= entry_ms]
    if before.empty:
        return "no_candle"
    df_slice = df.loc[: before.index[-1]]
    if len(df_slice) < ema_slow:
        return "insufficient"
    ema_f = calc_ema(df_slice, ema_fast)
    ema_s = calc_ema(df_slice, ema_slow)
    close = df_slice["close"].iloc[-1]
    ef = ema_f.iloc[-1]
    es = ema_s.iloc[-1]
    if close > ef and ef > es:
        return "up"
    if close < ef and ef < es:
        return "down"
    return "flat"


def _get_1m_df_at_entry(symbol: str, entry_time: float):
    """Fetch 1m klines ending at entry_time, return (df, idx) for last closed candle."""
    entry_ms = int(entry_time * 1000)
    start_ms = entry_ms - 60 * 60_000
    end_ms = entry_ms + 60_000
    try:
        df = get_klines(symbol, interval="1", limit=70, start_time=start_ms, end_time=end_ms)
    except Exception:
        return None, -1
    if df.empty or len(df) < 10:
        return None, -1
    df = add_all_indicators(df)
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["ts_ms"] = (df["timestamp"].astype("int64") // 1_000_000).astype("int64")
    # Last closed 1m candle: closed before entry
    closed = df[df["ts_ms"] + 60_000 <= entry_ms]
    if closed.empty:
        return None, -1
    idx = closed.index[-1]
    if idx < cfg.aggr_momentum_surge_candles:
        return None, -1
    return df, idx


def _check_impulse_at_time(symbol: str, entry_time: float, direction: str) -> str | None:
    """Check 1H RSI exhaustion at entry_time. Returns block reason or None."""
    if not cfg.aggr_impulse_enabled:
        return None
    entry_ms = int(entry_time * 1000)
    start_ms = entry_ms - 25 * 3_600_000
    end_ms = entry_ms + 3_600_000
    try:
        df = get_klines(symbol, interval="60", limit=25, start_time=start_ms, end_time=end_ms)
    except Exception:
        return None
    if len(df) < 2:
        return None
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["ts_ms"] = (df["timestamp"].astype("int64") // 1_000_000).astype("int64")
    closed = df[df["ts_ms"] + 3_600_000 <= entry_ms]
    if closed.empty:
        return None
    try:
        import pandas_ta as pta
        rsi_s = pta.rsi(df["close"], length=14)
        if rsi_s is not None and len(rsi_s) > 0:
            last_idx = closed.index[-1]
            if last_idx < len(rsi_s):
                rv = rsi_s.iloc[last_idx]
                if rv == rv:
                    rsi_1h = float(rv)
                    if direction == "long" and rsi_1h >= cfg.aggr_impulse_1h_rsi_ob:
                        return f"impulse_rsi(1H RSI {rsi_1h:.1f}>=70)"
                    if direction == "short" and rsi_1h <= cfg.aggr_impulse_1h_rsi_os:
                        return f"impulse_rsi(1H RSI {rsi_1h:.1f}<=30)"
    except Exception:
        pass
    return None


def _check_session_at_time(entry_time: float) -> str | None:
    """Return block reason if entry_time is in session block window."""
    if not cfg.aggr_session_filter_enabled:
        return None
    utc = _dt.datetime.fromtimestamp(entry_time, _dt.timezone.utc)
    utc_total_min = utc.hour * 60 + utc.minute
    for bh1, bm1, bh2, bm2 in cfg.aggr_session_block_windows:
        block_start = bh1 * 60 + bm1
        block_end = bh2 * 60 + bm2
        if block_start <= block_end:
            if block_start <= utc_total_min < block_end:
                return f"session_block(UTC {utc.hour:02d}:{utc.minute:02d})"
        else:
            if utc_total_min >= block_start or utc_total_min < block_end:
                return f"session_block(UTC {utc.hour:02d}:{utc.minute:02d})"
    return None


def _check_atr_exhaustion_static(df, idx: int) -> bool:
    """Check if recent candles have range > ATR mult."""
    if not cfg.aggr_atr_exhaustion_enabled:
        return False
    atr_val = df["atr"].iloc[idx] if "atr" in df.columns else 0
    if atr_val <= 0 or atr_val != atr_val:
        return False
    lookback = min(cfg.aggr_atr_exhaustion_lookback, idx)
    threshold = atr_val * cfg.aggr_atr_exhaustion_mult
    for i in range(1, lookback + 1):
        candle_range = df["high"].iloc[idx - i] - df["low"].iloc[idx - i]
        if candle_range > threshold:
            return True
    return False


def _would_pass_score_only(trade: sqlite3.Row, check_rsi: bool = True) -> tuple[bool, str]:
    """Score + RSI check. No gate, no API."""
    symbol = trade["symbol"]
    side = trade["side"]
    score = (trade["signal_strength"] or 0) * 100
    rsi = trade["rsi_at_entry"] or 0

    if check_rsi and rsi > 0:
        if side == "Buy":
            if rsi >= cfg.aggr_rsi_long_max:
                return False, f"rsi_block(rsi={rsi:.1f}>=65)"
            if cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high:
                return False, f"rsi_block(rsi={rsi:.1f} dead_zone_50_65)"
        else:
            if cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high:
                return False, f"rsi_block(rsi={rsi:.1f} dead_zone_45_55)"

    per_sym = PER_SYM_OVERRIDE.get(symbol, {})
    per_sym_min = per_sym.get(side) or per_sym.get("*")
    effective_min = per_sym_min if per_sym_min is not None else MIN_SCORE_ALIGNED
    if score < effective_min:
        return False, f"score_block({score}<{effective_min})"
    return True, "pass"


def _would_pass(trade: sqlite3.Row) -> tuple[bool, str]:
    """Gate + Score. No RSI, no klines filters."""
    symbol = trade["symbol"]
    side = trade["side"]
    entry_time = float(trade["entry_time"])
    score = (trade["signal_strength"] or 0) * 100

    trend_5m = _get_trend_at_time(symbol, entry_time, "5", cfg.aggr_5m_ema_fast, cfg.aggr_5m_ema_slow)
    trend_15m = _get_trend_at_time(
        symbol, entry_time, "15", cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow
    )

    if trend_5m in ("error", "insufficient", "no_candle") or trend_15m in (
        "error",
        "insufficient",
        "no_candle",
    ):
        return False, f"klines_error(5m={trend_5m},15m={trend_15m})"

    if side == "Buy":
        if trend_5m != "up" and trend_15m != "up":
            return False, f"gate_block(5m={trend_5m},15m={trend_15m})"
    else:
        if trend_5m != "down" and trend_15m != "down":
            return False, f"gate_block(5m={trend_5m},15m={trend_15m})"

    if side == "Buy":
        adverse = trend_5m == "down" or trend_15m == "down"
    else:
        adverse = trend_5m == "up" or trend_15m == "up"

    effective_min = MIN_SCORE_ADVERSE if adverse else MIN_SCORE_ALIGNED
    per_sym = PER_SYM_OVERRIDE.get(symbol, {})
    per_sym_min = per_sym.get(side) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min

    if score < effective_min:
        return False, f"score_block({score}<{effective_min},adverse={adverse})"

    return True, "pass"


def _would_pass_all_filters(trade: sqlite3.Row) -> tuple[bool, str]:
    """Full simulation: all filters (chop, strong candle, surge, ATR, whale, gate, impulse, session, score, RSI)."""
    symbol = trade["symbol"]
    side = trade["side"]
    entry_time = float(trade["entry_time"])
    score = (trade["signal_strength"] or 0) * 100
    rsi = trade["rsi_at_entry"] or 0
    direction = "long" if side == "Buy" else "short"

    # Session block
    sess = _check_session_at_time(entry_time)
    if sess:
        return False, sess

    # RSI dead zones
    if rsi > 0:
        if side == "Buy":
            if rsi >= cfg.aggr_rsi_long_max:
                return False, f"rsi_block(rsi={rsi:.1f}>=65)"
            if cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high:
                return False, f"rsi_block(rsi={rsi:.1f} dead_zone_50_65)"
        else:
            if cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high:
                return False, f"rsi_block(rsi={rsi:.1f} dead_zone_45_55)"

    # 1m klines for candle-based filters
    df, idx = _get_1m_df_at_entry(symbol, entry_time)
    if df is None or idx < 0:
        return False, "klines_1m_error"

    # Chop
    if cfg.aggr_chop_filter_enabled:
        df_slice = df.loc[: idx + 1]
        if len(df_slice) >= 25 and detect_chop(df_slice):
            return False, "chop_block"

    # Strong last candle
    if cfg.aggr_strong_candle_filter_enabled:
        o, c, h, l = df["open"].iloc[idx], df["close"].iloc[idx], df["high"].iloc[idx], df["low"].iloc[idx]
        body = abs(c - o)
        rng = h - l
        if rng > 0:
            body_ratio = body / rng
            candle_bullish = c > o
            candle_bearish = c < o
            if direction == "long" and candle_bullish and body_ratio >= cfg.aggr_strong_candle_body_ratio:
                return False, f"strong_candle_block(body/range={body_ratio:.2f})"
            if direction == "short" and candle_bearish and body_ratio >= cfg.aggr_strong_candle_body_ratio:
                return False, f"strong_candle_block(body/range={body_ratio:.2f})"

    # Surge
    surge_n = min(cfg.aggr_momentum_surge_candles, idx)
    if surge_n >= 2:
        price_start = df["close"].iloc[idx - surge_n]
        price_now = df["close"].iloc[idx]
        if price_start > 0:
            move_pct = (price_now - price_start) / price_start * 100
            if direction == "short" and move_pct > cfg.aggr_momentum_surge_pct:
                return False, f"surge_block(price up +{move_pct:.2f}%)"
            if direction == "long" and move_pct < -cfg.aggr_momentum_surge_pct:
                return False, f"surge_block(price down {move_pct:.2f}%)"

    # ATR exhaustion
    if _check_atr_exhaustion_static(df, idx):
        return False, "atr_exhaustion_block"

    # Whale
    if cfg.aggr_whale_enabled:
        vol = df["volume"].iloc[idx]
        vol_sma = df["vol_sma"].iloc[idx] if "vol_sma" in df.columns else 0
        if vol_sma > 0:
            vol_ratio = vol / vol_sma
            if vol_ratio >= cfg.aggr_whale_vol_block_mult:
                return False, f"whale_block(vol_ratio={vol_ratio:.1f}x)"

    # Gate (5m/15m)
    trend_5m = _get_trend_at_time(symbol, entry_time, "5", cfg.aggr_5m_ema_fast, cfg.aggr_5m_ema_slow)
    trend_15m = _get_trend_at_time(symbol, entry_time, "15", cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
    if trend_5m in ("error", "insufficient", "no_candle") or trend_15m in ("error", "insufficient", "no_candle"):
        return False, f"gate_klines_error(5m={trend_5m},15m={trend_15m})"
    if side == "Buy":
        if trend_5m != "up" and trend_15m != "up":
            return False, f"gate_block(5m={trend_5m},15m={trend_15m})"
    else:
        if trend_5m != "down" and trend_15m != "down":
            return False, f"gate_block(5m={trend_5m},15m={trend_15m})"

    # Impulse exhaustion
    imp = _check_impulse_at_time(symbol, entry_time, direction)
    if imp:
        return False, imp

    # 1H block (for specific symbols)
    if symbol in cfg.aggr_1h_block_symbols:
        trend_1h = _get_trend_at_time(symbol, entry_time, "60", 9, 21)
        if trend_1h and trend_1h not in ("error", "insufficient", "no_candle"):
            if (direction == "long" and trend_1h == "down") or (direction == "short" and trend_1h == "up"):
                return False, f"1h_block(1H={trend_1h})"

    # Score
    adverse = (side == "Buy" and (trend_5m == "down" or trend_15m == "down")) or \
              (side == "Sell" and (trend_5m == "up" or trend_15m == "up"))
    effective_min = MIN_SCORE_ADVERSE if adverse else MIN_SCORE_ALIGNED
    per_sym = PER_SYM_OVERRIDE.get(symbol, {})
    per_sym_min = per_sym.get(side) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min
    if score < effective_min:
        return False, f"score_block({score}<{effective_min})"

    return True, "pass"


def run(score_only: bool = False, all_filters: bool = False) -> None:
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
           ORDER BY exit_time ASC"""
    ).fetchall()
    conn.close()

    if not rows:
        print("No closed aggr trades found.")
        return

    passed = []
    failed = []
    fail_reasons = defaultdict(int)

    if all_filters:
        would_pass_fn = _would_pass_all_filters
        mode_label = "all-filters"
    elif score_only:
        would_pass_fn = lambda r: _would_pass_score_only(r)
        mode_label = "score+RSI only"
    else:
        would_pass_fn = _would_pass
        mode_label = "gate+score"

    print(f"Analyzing {len(rows)} trades ({mode_label})...")
    for i, r in enumerate(rows):
        ok, reason = would_pass_fn(r)
        if ok:
            passed.append(r)
        else:
            failed.append(r)
            fail_reasons[reason] += 1
        if (all_filters or not score_only) and (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(rows)}...")
        if (all_filters or not score_only) and i > 0 and i % 5 == 0:
            time.sleep(0.25)

    # Stats
    p_wins = [t for t in passed if t["pnl_usd"] >= 0]
    p_losses = [t for t in passed if t["pnl_usd"] < 0]
    p_total = len(passed)
    p_wr = len(p_wins) / p_total * 100 if p_total else 0
    p_gross_profit = sum(t["pnl_usd"] for t in p_wins)
    p_gross_loss = sum(t["pnl_usd"] for t in p_losses)
    p_net = p_gross_profit + p_gross_loss
    p_avg_win = p_gross_profit / len(p_wins) if p_wins else 0
    p_avg_loss = p_gross_loss / len(p_losses) if p_losses else 0
    p_pf = abs(p_gross_profit / p_gross_loss) if p_gross_loss != 0 else float("inf")
    # pnl_usd from DB = Bybit closedPnl (already net, fees included)

    all_wins = [t for t in rows if t["pnl_usd"] >= 0]
    all_losses = [t for t in rows if t["pnl_usd"] < 0]
    all_wr = len(all_wins) / len(rows) * 100
    all_net = sum(t["pnl_usd"] for t in rows)
    all_pf = abs(sum(t["pnl_usd"] for t in all_wins) / sum(t["pnl_usd"] for t in all_losses)) if all_losses and sum(t["pnl_usd"] for t in all_losses) != 0 else 0

    rules_desc = {
        "score+RSI only": "Score >= per-symbol + RSI dead zones (Buy: 50-65; Sell: 45-55)",
        "gate+score": "Gate (5m/15m) + Score >= 80 aligned / 90 adverse",
        "all-filters": "ALL: chop, strong_candle, surge, ATR_exhaustion, whale, gate, impulse, session, score, RSI",
    }[mode_label]

    lines = [
        "=" * 70,
        f"BACKTEST: Past trades vs CURRENT rules ({mode_label})",
        "=" * 70,
        "",
        f"Rules: {rules_desc}",
        "",
        "---",
        "",
        "ALL TRADES (original):",
        f"  Total: {len(rows)} | Wins: {len(all_wins)} | Losses: {len(all_losses)}",
        f"  WR: {all_wr:.1f}% | PnL: ${all_net:.2f} (net) | PF: {all_pf:.2f}",
        "",
        "---",
        "",
        "WOULD PASS (simulated):",
        f"  Total: {p_total} | Wins: {len(p_wins)} | Losses: {len(p_losses)}",
        f"  WR: {p_wr:.1f}% | PnL: ${p_net:.2f} (net) | PF: {p_pf:.2f}",
        f"  Avg Win: ${p_avg_win:.4f} | Avg Loss: ${p_avg_loss:.4f}",
        "",
        "WOULD FAIL (blocked):",
        f"  Total: {len(failed)}",
        "",
        "Fail reasons:",
    ]
    for reason, cnt in sorted(fail_reasons.items(), key=lambda x: -x[1]):
        lines.append(f"  {reason}: {cnt}")

    lines.extend(["", "---", "", "By symbol (PASSED only):"])
    by_sym = defaultdict(list)
    for t in passed:
        by_sym[t["symbol"]].append(t)
    for sym in sorted(by_sym.keys()):
        trades = by_sym[sym]
        wins = sum(1 for t in trades if t["pnl_usd"] >= 0)
        pnl = sum(t["pnl_usd"] for t in trades)
        wr = wins / len(trades) * 100
        lines.append(f"  {sym}: n={len(trades)} WR={wr:.1f}% PnL=${pnl:.2f}")

    lines.extend(["", "By side (PASSED only):"])
    by_side = defaultdict(list)
    for t in passed:
        by_side[t["side"]].append(t)
    for side in ["Buy", "Sell"]:
        if side not in by_side:
            continue
        trades = by_side[side]
        wins = sum(1 for t in trades if t["pnl_usd"] >= 0)
        pnl = sum(t["pnl_usd"] for t in trades)
        wr = wins / len(trades) * 100
        lines.append(f"  {side}: n={len(trades)} WR={wr:.1f}% PnL=${pnl:.2f}")

    lines.extend(["", "=" * 70])
    print("\n".join(lines))


if __name__ == "__main__":
    import sys
    run(
        score_only="--score-only" in sys.argv,
        all_filters="--all-filters" in sys.argv or "--full-all" in sys.argv,
    )
