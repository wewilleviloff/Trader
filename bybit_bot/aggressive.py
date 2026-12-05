"""Aggressive scalping mode v5.

Key changes vs v4:
  - TP closer (2.0x ATR vs 3.0x) — realistic R:R 1:1.3
  - Tiered stale-profit (T1/T2/T3) based on % of TP captured, not flat timer
  - Market regime filter (BB squeeze + ATR compression) — skip chop
  - Monitor 3s (was 7s) — faster trailing reaction
  - RSI short min 45 (was 35) — no selling in oversold
  - ATR-based dynamic BE threshold (was fixed 0.25%)
  - Progressive trailing SL after BE — lock in profit incrementally

Dual-loop architecture:
  SCAN  (every 60s) — score-based signal on 5m candles (EMA, MACD, ADX, BB, S/R, Volume)
  MONITOR (every 3s) — manage open positions: trailing SL, TP, circuit breaker
"""
from __future__ import annotations

import os
import signal as _signal
import sys
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

from bybit_bot.config import cfg
from bybit_bot.dashboard import render_dashboard

# #region agent log
def _dbg_log(location: str, message: str, data: dict, hypothesis_id: str = "A") -> None:
    try:
        import json
        p = {"sessionId": "2fa9be", "location": location, "message": message, "data": data, "timestamp": int(time.time() * 1000), "hypothesisId": hypothesis_id}
        with open(Path(__file__).resolve().parent.parent / "debug-2fa9be.log", "a", encoding="utf-8") as f:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    except Exception:
        pass
# #endregion
from bybit_bot.indicators import (
    add_all_indicators,
    detect_chop,
    find_sr_levels,
    is_bullish_engulfing,
    is_bearish_engulfing,
    is_pin_bar_bullish,
    is_pin_bar_bearish,
    close_in_upper_third,
    close_in_lower_third,
)
from bybit_bot.logger import setup_logging, get_logger
from bybit_bot.market_data import get_klines, get_session, get_wallet_balance
from bybit_bot.order_manager import (
    close_position,
    ensure_leverage,
    get_exchange_closed_pnl,
    modify_sl_tp,
    open_position,
)
from bybit_bot.risk_manager import round_qty, round_price
from bybit_bot.trade_journal import get_pnl_since, get_stats, get_trades_by_symbol, get_trades_wl_by_symbol, get_trades_last_hour, record_close, record_open
from bybit_bot.websocket_client import WsClient

log = get_logger(__name__)
trade_log = get_logger("bybit_bot.trades")

_running = True


def _shutdown(signum, frame):
    global _running
    log.info("Shutdown signal received (%s), stopping...", signum)
    _running = False


# ---------------------------------------------------------------------------
# Tracked position (lightweight, aggressive-specific)
# ---------------------------------------------------------------------------
TAKER_FEE_RATE = 0.00055   # Bybit taker fee 0.055%
MAKER_FEE_RATE = 0.0002    # Bybit maker fee 0.02%


@dataclass
class AggrPosition:
    symbol: str
    side: str          # "Buy" or "Sell"
    qty: float
    entry_price: float
    sl_price: float
    tp_price: float
    open_time: float = field(default_factory=time.time)
    breakeven_moved: bool = False
    trail_level: int = 0         # 0=initial, 1=BE, 2+=progressive steps
    atr_at_entry: float = 0.0   # ATR value for dynamic BE/trailing
    journal_id: int = 0
    peak_pnl_usd: float = 0.0  # watermark: best PnL during position lifetime

    @property
    def notional(self) -> float:
        return self.entry_price * self.qty

    @property
    def fee_usd(self) -> float:
        """Round-trip commission: entry (taker) + exit (maker if limit TP enabled)."""
        exit_rate = MAKER_FEE_RATE if cfg.aggr_tp_limit_order else TAKER_FEE_RATE
        return self.notional * (TAKER_FEE_RATE + exit_rate)

    @property
    def min_profit_usd(self) -> float:
        """Minimum raw PnL to ensure net-positive after fees (2x fee buffer)."""
        return self.fee_usd * 2


# ---------------------------------------------------------------------------
# 5M trend filter — fast-reacting (catches moves sooner than 15m)
# ---------------------------------------------------------------------------
_5m_cache: dict[str, tuple[str | None, float]] = {}


def _get_5m_trend(symbol: str, df_entry=None) -> str | None:
    """Return 'up', 'down', or None based on 5m EMA alignment. Cached.
    When entry_tf is 5m, uses entry EMA (9/21) to avoid conflict with entry signal.
    If df_entry is provided (5m data), uses it instead of fetching — saves API call.
    """
    if not cfg.aggr_5m_trend_enabled:
        return None

    entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
    use_entry_ema = entry_tf == "5"
    ema_fast = cfg.ema_fast if use_entry_ema else cfg.aggr_5m_ema_fast
    ema_slow = cfg.ema_slow if use_entry_ema else cfg.aggr_5m_ema_slow

    cached = _5m_cache.get(symbol)
    if cached and (time.time() - cached[1]) < cfg.aggr_5m_cache_seconds:
        return cached[0]

    trend: str | None = None
    try:
        if df_entry is not None and not df_entry.empty and use_entry_ema:
            from bybit_bot.indicators import calc_ema
            ema_f = calc_ema(df_entry, ema_fast)
            ema_s = calc_ema(df_entry, ema_slow)
            idx = len(df_entry) - 2  # last closed candle (match entry logic)
            if ema_f.iloc[idx] > ema_s.iloc[idx]:
                trend = "up"
            elif ema_f.iloc[idx] < ema_s.iloc[idx]:
                trend = "down"
        else:
            df = get_klines(symbol, interval="5", limit=50)
            from bybit_bot.indicators import calc_ema
            ema_f = calc_ema(df, ema_fast)
            ema_s = calc_ema(df, ema_slow)
            if ema_f.iloc[-1] > ema_s.iloc[-1]:
                trend = "up"
            elif ema_f.iloc[-1] < ema_s.iloc[-1]:
                trend = "down"
    except Exception as e:
        log.warning("5M trend check failed for %s: %s", symbol, e)

    _5m_cache[symbol] = (trend, time.time())
    log.debug("5M %s trend: %s", symbol, trend or "flat")
    return trend


# ---------------------------------------------------------------------------
# HTF trend filter — cached 15m EMA direction
# ---------------------------------------------------------------------------
_htf_cache: dict[str, tuple[str | None, float]] = {}


def _get_htf_trend(symbol: str) -> str | None:
    """Return 'up', 'down', or None based on 15m EMA alignment. Cached."""
    cached = _htf_cache.get(symbol)
    if cached and (time.time() - cached[1]) < cfg.aggr_htf_cache_seconds:
        return cached[0]

    trend: str | None = None
    try:
        df = get_klines(symbol, interval=cfg.aggr_htf_interval, limit=50)
        from bybit_bot.indicators import calc_ema
        ema_f = calc_ema(df, cfg.aggr_htf_ema_fast)
        ema_s = calc_ema(df, cfg.aggr_htf_ema_slow)
        if ema_f.iloc[-1] > ema_s.iloc[-1]:
            trend = "up"
        elif ema_f.iloc[-1] < ema_s.iloc[-1]:
            trend = "down"
    except Exception as e:
        log.warning("HTF trend check failed for %s: %s", symbol, e)

    _htf_cache[symbol] = (trend, time.time())
    log.debug("HTF %s trend: %s", symbol, trend or "flat")
    return trend


# ---------------------------------------------------------------------------
# 1H trend filter — cached hourly EMA direction (stronger than 15M)
# ---------------------------------------------------------------------------
_1h_cache: dict[str, tuple[str | None, float]] = {}


def _get_1h_trend(symbol: str) -> str | None:
    """Return 'up', 'down', or None based on 1H EMA alignment. Cached."""
    if not cfg.aggr_1h_trend_enabled:
        return None

    cached = _1h_cache.get(symbol)
    if cached and (time.time() - cached[1]) < cfg.aggr_1h_cache_seconds:
        return cached[0]

    trend: str | None = None
    try:
        df = get_klines(symbol, interval="60", limit=50)
        from bybit_bot.indicators import calc_ema
        ema_f = calc_ema(df, cfg.aggr_htf_ema_fast)
        ema_s = calc_ema(df, cfg.aggr_htf_ema_slow)
        if ema_f.iloc[-1] > ema_s.iloc[-1]:
            trend = "up"
        elif ema_f.iloc[-1] < ema_s.iloc[-1]:
            trend = "down"
    except Exception as e:
        log.warning("1H trend check failed for %s: %s", symbol, e)

    _1h_cache[symbol] = (trend, time.time())
    log.debug("1H %s trend: %s", symbol, trend or "flat")
    return trend


# ---------------------------------------------------------------------------
# 4H trend filter — cached
# ---------------------------------------------------------------------------
_4h_cache: dict[str, tuple[str | None, float]] = {}


def _get_4h_trend(symbol: str) -> str | None:
    """Return 'up', 'down', or None based on 4H EMA alignment. Cached."""
    if not cfg.aggr_4h_trend_enabled:
        return None

    cached = _4h_cache.get(symbol)
    if cached and (time.time() - cached[1]) < cfg.aggr_4h_cache_seconds:
        return cached[0]

    trend: str | None = None
    try:
        df = get_klines(symbol, interval="240", limit=50)
        from bybit_bot.indicators import calc_ema
        ema_f = calc_ema(df, cfg.aggr_htf_ema_fast)
        ema_s = calc_ema(df, cfg.aggr_htf_ema_slow)
        if ema_f.iloc[-1] > ema_s.iloc[-1]:
            trend = "up"
        elif ema_f.iloc[-1] < ema_s.iloc[-1]:
            trend = "down"
    except Exception as e:
        log.warning("4H trend check failed for %s: %s", symbol, e)

    _4h_cache[symbol] = (trend, time.time())
    log.debug("4H %s trend: %s", symbol, trend or "flat")
    return trend


# ---------------------------------------------------------------------------
# 1D trend filter — cached
# ---------------------------------------------------------------------------
_1d_cache: dict[str, tuple[str | None, float]] = {}


def _get_1d_trend(symbol: str) -> str | None:
    """Return 'up', 'down', or None based on 1D EMA alignment. Cached."""
    if not cfg.aggr_1d_trend_enabled:
        return None

    cached = _1d_cache.get(symbol)
    if cached and (time.time() - cached[1]) < cfg.aggr_1d_cache_seconds:
        return cached[0]

    trend: str | None = None
    try:
        df = get_klines(symbol, interval="D", limit=50)
        from bybit_bot.indicators import calc_ema
        ema_f = calc_ema(df, cfg.aggr_htf_ema_fast)
        ema_s = calc_ema(df, cfg.aggr_htf_ema_slow)
        if ema_f.iloc[-1] > ema_s.iloc[-1]:
            trend = "up"
        elif ema_f.iloc[-1] < ema_s.iloc[-1]:
            trend = "down"
    except Exception as e:
        log.warning("1D trend check failed for %s: %s", symbol, e)

    _1d_cache[symbol] = (trend, time.time())
    log.debug("1D %s trend: %s", symbol, trend or "flat")
    return trend


# ---------------------------------------------------------------------------
# Funding rate — cached (for block thresholds)
# ---------------------------------------------------------------------------
_funding_cache: dict[str, tuple[float, float]] = {}  # symbol -> (rate, ts)


def _get_funding_cached(symbol: str) -> float:
    """Return funding rate (decimal). Cached ~60s."""
    from bybit_bot.market_data import get_funding_rate
    cached = _funding_cache.get(symbol)
    if cached and (time.time() - cached[1]) < 60:
        return cached[0]
    rate = get_funding_rate(symbol)
    _funding_cache[symbol] = (rate, time.time())
    return rate


# ---------------------------------------------------------------------------
# Impulse exhaustion — block late entries after extended 1H moves
# ---------------------------------------------------------------------------
_impulse_cache: dict[str, tuple[str | None, float | None, float]] = {}  # symbol -> (block_dir, rsi_1h, ts)


def _check_impulse_exhaustion(symbol: str, direction: str) -> str | None:
    """Return a block reason string if 1H RSI is extreme (OB/OS), or None if OK.

    Only 1H RSI check: overbought (>=70) blocks Buy, oversold (<=30) blocks Sell.
    """
    if not cfg.aggr_impulse_enabled:
        return None

    cached = _impulse_cache.get(symbol)
    if cached and (time.time() - cached[2]) < cfg.aggr_impulse_cache_seconds:
        _, rsi_1h = cached[0], cached[1]
    else:
        rsi_1h = None
        try:
            df = get_klines(symbol, interval="60", limit=20)
            import pandas_ta as pta
            rsi_s = pta.rsi(df["close"], length=14)
            if rsi_s is not None and len(rsi_s) > 0:
                rv = rsi_s.iloc[-2]  # last closed candle
                if rv == rv:  # not NaN
                    rsi_1h = float(rv)
        except Exception as e:
            log.debug("Impulse exhaustion check failed for %s: %s", symbol, e)

        _impulse_cache[symbol] = (None, rsi_1h, time.time())

    if rsi_1h is not None:
        if direction == "long" and rsi_1h >= cfg.aggr_impulse_1h_rsi_ob:
            return f"IMPULSE_RSI: 1H RSI {rsi_1h:.1f} >= {cfg.aggr_impulse_1h_rsi_ob} (overbought) → block Buy"
        if direction == "short" and rsi_1h <= cfg.aggr_impulse_1h_rsi_os:
            return f"IMPULSE_RSI: 1H RSI {rsi_1h:.1f} <= {cfg.aggr_impulse_1h_rsi_os} (oversold) → block Sell"

    return None


# ---------------------------------------------------------------------------
# ATR exhaustion check — detect peak moves (candle range > N x ATR)
# ---------------------------------------------------------------------------
_atr_exhaustion_cache: dict[str, tuple[bool, float]] = {}  # symbol -> (exhausted, ts)


def _check_atr_exhaustion(symbol: str, df=None, atr_val: float = 0) -> bool:
    """Return True if recent candles show range > aggr_atr_exhaustion_mult x ATR."""
    if not cfg.aggr_atr_exhaustion_enabled:
        return False
    cached = _atr_exhaustion_cache.get(symbol)
    if cached and time.time() - cached[1] < 5:
        return cached[0]
    try:
        if df is None or df.empty:
            entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
            df = get_klines(symbol, interval=entry_tf, limit=30)
            df = add_all_indicators(df)
        if atr_val <= 0:
            atr_val = df["atr"].iloc[-1] if "atr" in df.columns else 0
            if atr_val != atr_val:
                atr_val = 0
        if atr_val <= 0:
            _atr_exhaustion_cache[symbol] = (False, time.time())
            return False
        lookback = min(cfg.aggr_atr_exhaustion_lookback, len(df) - 1)
        threshold = atr_val * cfg.aggr_atr_exhaustion_mult
        for i in range(-lookback, 0):
            candle_range = df["high"].iloc[i] - df["low"].iloc[i]
            if candle_range > threshold:
                _atr_exhaustion_cache[symbol] = (True, time.time())
                return True
        _atr_exhaustion_cache[symbol] = (False, time.time())
        return False
    except Exception:
        _atr_exhaustion_cache[symbol] = (False, time.time())
        return False


# ---------------------------------------------------------------------------
# Whale / volume spike state (for dashboard display)
# ---------------------------------------------------------------------------
# "block" = vol >= whale_block_mult (blue dot), "boost" = vol >= whale_boost_mult in signal dir (yellow), None = normal
_whale_state_cache: dict[str, tuple[str | None, float]] = {}  # symbol -> (state, ts)


# ---------------------------------------------------------------------------
# Session filter state (for dashboard display)
# ---------------------------------------------------------------------------
# "quiet" = quiet hours (blue dot), "boost" = kill zone (yellow), None = normal
_session_state_cache: dict[str, tuple[str | None, float]] = {}  # symbol -> (state, ts)


def _get_current_session_state() -> str | None:
    """Return current session state: 'block', 'quiet', 'boost', or None. Used for dashboard."""
    if not cfg.aggr_session_filter_enabled:
        return None
    import datetime as _dt
    _now_utc = _dt.datetime.utcnow()
    utc_hour = _now_utc.hour
    utc_minute = _now_utc.minute
    utc_total_min = utc_hour * 60 + utc_minute
    for bh1, bm1, bh2, bm2 in cfg.aggr_session_block_windows:
        block_start = bh1 * 60 + bm1
        block_end = bh2 * 60 + bm2
        if block_start <= block_end:
            if block_start <= utc_total_min < block_end:
                return "block"
        else:
            if utc_total_min >= block_start or utc_total_min < block_end:
                return "block"
    if any(start <= utc_hour < end for start, end in cfg.aggr_session_quiet_hours):
        return "quiet"
    if any(start <= utc_hour < end for start, end in cfg.aggr_session_kill_zones):
        return "boost"
    return None


# ---------------------------------------------------------------------------
# Per-pair RSI cache (for dashboard RSI block indicator)
# ---------------------------------------------------------------------------
_rsi_cache: dict[str, tuple[float, float]] = {}  # symbol -> (rsi, ts)


# ---------------------------------------------------------------------------
# Per-pair score cache (for dashboard display)
# ---------------------------------------------------------------------------
_score_cache: dict[str, tuple[int, str]] = {}   # symbol -> (score, direction)

# Previous scan score for spike detection (symbol -> (score, direction, timestamp))
_score_prev: dict[str, tuple[int, str, float]] = {}


def _is_score_spike(symbol: str, score: int, direction: str) -> bool:
    """Return True if score changed too sharply — likely wick/flash, skip entry."""
    prev = _score_prev.get(symbol)
    if not prev:
        return False
    prev_score, prev_dir, prev_ts = prev
    age = time.time() - prev_ts
    if age > cfg.aggr_score_spike_window_sec:
        return False
    if age < 2:
        return False
    if abs(score - prev_score) > cfg.aggr_score_spike_delta:
        return True
    # Direction flip with big score change
    if direction[0] != prev_dir and abs(score - prev_score) > 20:
        return True
    return False


# ---------------------------------------------------------------------------
# Signal generation — entry TF candles (5m default), scoring system
# ---------------------------------------------------------------------------
def _aggressive_signal(symbol: str) -> Optional[dict]:
    """Score-based signal on entry TF candles (5m default — less noise than 1m).
    Returns dict(side, entry_price, sl_price, tp_price, score, ...) or None.
    """
    entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
    try:
        df = get_klines(symbol, interval=entry_tf, limit=50)
    except Exception as e:
        log.error("Failed to fetch %sm klines for %s: %s", entry_tf, symbol, e)
        return None

    df = add_all_indicators(df)

    # Spread check: skip if spread > per-symbol limit
    from bybit_bot.market_data import get_spread_pct
    spread = get_spread_pct(symbol)
    max_spread = cfg.aggr_max_spread_pct.get(symbol, 0.08)
    if spread is not None and spread > max_spread:
        log.debug("AGGR %s: spread %.3f%% > %.3f%%, skip", symbol, spread, max_spread)
        return None

    # Chop filter: use aggr_chop_tf (5m default) — less noise than 1m
    chop_skip = getattr(cfg, "aggr_chop_skip_symbols", None) or []
    if cfg.aggr_chop_filter_enabled and symbol not in chop_skip:
        chop_tf = getattr(cfg, "aggr_chop_tf", None) or entry_tf
        df_for_chop = df
        if chop_tf != entry_tf:
            try:
                df_for_chop = get_klines(symbol, interval=chop_tf, limit=50)
                df_for_chop = add_all_indicators(df_for_chop)
            except Exception:
                pass
        if detect_chop(df_for_chop):
            log.debug("AGGR %s: CHOP detected on %sm — skipping", symbol, chop_tf)
            _score_cache[symbol] = (0, "-")
            return None

    ema_fast_col = f"ema_{cfg.ema_fast}"
    ema_slow_col = f"ema_{cfg.ema_slow}"

    for col in [ema_fast_col, ema_slow_col, "rsi", "vol_sma"]:
        if col not in df.columns:
            log.debug("AGGR %s: missing column %s", symbol, col)
            return None

    if len(df) < cfg.ema_slow + 3 or len(df) < 2:
        return None

    idx = len(df) - 2  # last closed candle (iloc[-2])
    ema_f = df[ema_fast_col]
    ema_s = df[ema_slow_col]
    close = df["close"].iloc[idx]
    rsi = float(df["rsi"].iloc[idx])
    if rsi == rsi:  # not NaN
        _rsi_cache[symbol] = (rsi, time.time())
    vol = df["volume"].iloc[idx]
    vol_sma = df["vol_sma"].iloc[idx]

    if rsi != rsi or vol_sma != vol_sma:
        return None

    ema_aligned_long = ema_f.iloc[idx] > ema_s.iloc[idx]
    ema_aligned_short = ema_f.iloc[idx] < ema_s.iloc[idx]

    # Hard gate: must have EMA alignment + RSI in range (Buy 40-72, Sell 28-60)
    direction = None
    if ema_aligned_long and cfg.aggr_rsi_long_min <= rsi <= cfg.aggr_rsi_long_max:
        direction = "long"
    if direction is None and ema_aligned_short and cfg.aggr_rsi_short_min <= rsi <= cfg.aggr_rsi_short_max:
        direction = "short"

    if direction is None:
        _score_cache[symbol] = (0, "-")
        return None

    # Hard gate: anti-chase — skip if price too far from EMA
    ema_dist_pct = abs(close - ema_f.iloc[idx]) / close * 100
    if ema_dist_pct > cfg.aggr_max_ema_distance_pct:
        log.debug("AGGR %s: chase skip — dist from EMA %.2f%% > %.2f%%", symbol, ema_dist_pct, cfg.aggr_max_ema_distance_pct)
        _score_cache[symbol] = (0, "-")
        return None

    # --- SCORING SYSTEM (0-100+) ---
    score = 0
    score_parts: list[str] = []

    # 1. EMA aligned (+20) — already passed
    score += 20
    score_parts.append("EMA+20")

    # 1b. RSI dead zone penalty (45-65 Buy, 45-56 Sell)
    if direction == "long" and (cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high):
        score -= 10
        score_parts.append("RSI_dz-10")
    elif direction == "short" and (cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high):
        score -= 10
        score_parts.append("RSI_dz-10")

    # 2. Momentum: 2 of last 3 closed candles in direction (+15)
    n = min(cfg.aggr_momentum_candles + 1, idx + 1)
    if n >= 2:
        if direction == "long":
            mom_count = sum(1 for i in range(n) if idx - i >= 0 and df["close"].iloc[idx - i] > df["open"].iloc[idx - i])
        else:
            mom_count = sum(1 for i in range(n) if idx - i >= 0 and df["close"].iloc[idx - i] < df["open"].iloc[idx - i])
        if mom_count >= 2:
            score += 15
            score_parts.append("MOM+15")

    # 3a. 5M trend aligned (+15), counter-trend (-15 penalty)
    # When entry_tf is 5m, pass df to avoid duplicate fetch; uses entry EMA 9/21
    trend_5m = _get_5m_trend(symbol, df_entry=df if entry_tf == "5" else None)
    if (direction == "long" and trend_5m == "up") or \
       (direction == "short" and trend_5m == "down"):
        score += 15
        score_parts.append("5M+15")
    elif (direction == "long" and trend_5m == "down") or \
         (direction == "short" and trend_5m == "up"):
        score -= 15
        score_parts.append("5M-15")

    # 3b. HTF 15M trend aligned (+20), counter-trend (-20 penalty)
    htf_trend = _get_htf_trend(symbol)
    if (direction == "long" and htf_trend == "up") or \
       (direction == "short" and htf_trend == "down"):
        score += 20
        score_parts.append("HTF+20")
    elif (direction == "long" and htf_trend == "down") or \
         (direction == "short" and htf_trend == "up"):
        score -= 20
        score_parts.append("HTF-20")

    # 4. MACD histogram confirms direction (+15)
    macd_hist = df.get("macd_hist")
    if macd_hist is not None and len(macd_hist) > 0:
        mh = macd_hist.iloc[idx]
        if mh == mh:
            if (direction == "long" and mh > 0) or (direction == "short" and mh < 0):
                score += 15
                score_parts.append("MACD+15")

    # 5. ADX > threshold (+10) — trend has strength
    adx_val = df.get("adx")
    if adx_val is not None and len(adx_val) > 0:
        adx = adx_val.iloc[idx]
        if adx == adx and adx >= cfg.aggr_adx_min:
            score += 10
            score_parts.append("ADX+10")

    # 6. Volume above average (+10), strong volume bonus (+5 extra)
    vol_ratio = vol / vol_sma if vol_sma > 0 else 0
    if vol_ratio >= cfg.aggr_volume_ratio_min:
        score += 10
        score_parts.append("VOL+10")
        if vol_ratio >= 1.5:
            score += 5
            score_parts.append("VOL++5")

    # 7. S/R proximity check (+10 if clear, 0 if near level)
    sr_levels = find_sr_levels(df)
    near_sr = False
    if sr_levels:
        for lvl in sr_levels:
            dist_pct = abs(close - lvl) / close * 100
            if dist_pct < cfg.aggr_sr_proximity_pct:
                near_sr = True
                break
    if not near_sr:
        score += 10
        score_parts.append("SR+10")

    # 8. Bollinger Band position (+10 if trending side, +5 if mean-revert side)
    bb_mid = df.get("bb_mid")
    if bb_mid is not None and len(bb_mid) > 0:
        bbm = bb_mid.iloc[idx]
        if bbm == bbm:
            if (direction == "long" and close > bbm) or \
               (direction == "short" and close < bbm):
                score += 10
                score_parts.append("BB+10")
            elif (direction == "long" and close < bbm) or \
                 (direction == "short" and close > bbm):
                score += 5
                score_parts.append("BB+5")

    # 9. Pullback: EMA distance gradation (0-0.2% +15, 0.2-0.4% +10, 0.4-0.65% 0)
    # ema_dist_pct from chase gate above; >0.65% already blocked
    if ema_dist_pct <= cfg.aggr_ema_distance_strong_pullback_pct:
        score += 15
        score_parts.append("PULL+15")
    elif ema_dist_pct <= cfg.aggr_ema_distance_pullback_pct:
        score += 10
        score_parts.append("PULL+10")

    # 10. VWAP proximity (+10)
    vwap_col = df.get("vwap")
    if vwap_col is not None and len(vwap_col) > 0:
        vwap = vwap_col.iloc[idx]
        if vwap == vwap and vwap > 0:
            vwap_dist_pct = abs(close - vwap) / close * 100
            if vwap_dist_pct < cfg.aggr_vwap_proximity_pct:
                score += 10
                score_parts.append("VWAP+10")

    # 11. Candle structure (max +10 total)
    candle_bonus = 0
    if direction == "long":
        if is_bullish_engulfing(df, idx):
            candle_bonus += 5
        if is_pin_bar_bullish(df, idx) or close_in_lower_third(df, idx):
            candle_bonus += 5
    else:
        if is_bearish_engulfing(df, idx):
            candle_bonus += 5
        if is_pin_bar_bearish(df, idx) or close_in_upper_third(df, idx):
            candle_bonus += 5
    candle_bonus = min(candle_bonus, 10)
    if candle_bonus > 0:
        score += candle_bonus
        score_parts.append(f"CNDL+{candle_bonus}")

    _score_cache[symbol] = (score, direction[0].upper())

    log.debug(
        "AGGR %s: score=%d/100 dir=%s | %s",
        symbol, score, direction, " ".join(score_parts),
    )

    # Strong last candle filter: block if last closed candle is strong in signal direction (chasing at peak)
    if cfg.aggr_strong_candle_filter_enabled:
        o, c, h, l = df["open"].iloc[idx], df["close"].iloc[idx], df["high"].iloc[idx], df["low"].iloc[idx]
        body = abs(c - o)
        rng = h - l
        if rng > 0:
            body_ratio = body / rng
            candle_bullish = c > o
            candle_bearish = c < o
            if direction == "long" and candle_bullish and body_ratio >= cfg.aggr_strong_candle_body_ratio:
                log.info("AGGR %s: STRONG CANDLE BLOCK — last candle body/range=%.2f >= %.2f (chasing Buy), blocking",
                         symbol, body_ratio, cfg.aggr_strong_candle_body_ratio)
                return None
            if direction == "short" and candle_bearish and body_ratio >= cfg.aggr_strong_candle_body_ratio:
                log.info("AGGR %s: STRONG CANDLE BLOCK — last candle body/range=%.2f >= %.2f (chasing Sell), blocking",
                         symbol, body_ratio, cfg.aggr_strong_candle_body_ratio)
                return None

    # Momentum surge filter: block if price surging against signal direction
    surge_n = min(cfg.aggr_momentum_surge_candles, idx)
    if surge_n >= 2:
        price_start = df["close"].iloc[idx - surge_n]
        price_now = close
        if price_start > 0:
            move_pct = (price_now - price_start) / price_start * 100
            if direction == "short" and move_pct > cfg.aggr_momentum_surge_pct:
                log.info("AGGR %s: SURGE BLOCK — price up +%.2f%% in %d candles, blocking Sell", symbol, move_pct, surge_n)
                return None
            if direction == "long" and move_pct < -cfg.aggr_momentum_surge_pct:
                log.info("AGGR %s: SURGE BLOCK — price down %.2f%% in %d candles, blocking Buy", symbol, move_pct, surge_n)
                return None

    # ATR exhaustion filter: block if recent candle range > N x ATR (peak move)
    if _check_atr_exhaustion(symbol, df, atr_val=df["atr"].iloc[idx] if "atr" in df.columns else 0):
        log.info("AGGR %s: ATR EXHAUSTION — candle range > %.1fx ATR, blocking entry", symbol, cfg.aggr_atr_exhaustion_mult)
        return None

    # Whale / volume spike detection: 1.5-2.5x boost, 2.5-4x neutral, >4x block
    if cfg.aggr_whale_enabled and vol_ratio > 0:
        if vol_ratio >= cfg.aggr_whale_vol_block_mult:
            _whale_state_cache[symbol] = ("block", time.time())
            log.info("AGGR %s: WHALE BLOCK — vol_ratio %.1fx >= %.1fx, blocking entry", symbol, vol_ratio, cfg.aggr_whale_vol_block_mult)
            return None
        elif vol_ratio >= cfg.aggr_whale_vol_boost_mult and vol_ratio < cfg.aggr_whale_vol_neutral_high:
            _whale_state_cache[symbol] = ("boost", time.time())
            score += cfg.aggr_whale_vol_boost_score
            score_parts.append(f"WHALE+{cfg.aggr_whale_vol_boost_score}")
        else:
            _whale_state_cache[symbol] = (None, time.time())
    else:
        _whale_state_cache[symbol] = (None, time.time())

    # Session filter: hard block → quiet hours → kill zones (per-symbol or global)
    if cfg.aggr_session_filter_enabled:
        import datetime as _dt
        _now_utc = _dt.datetime.utcnow()
        utc_hour = _now_utc.hour
        utc_minute = _now_utc.minute
        utc_total_min = utc_hour * 60 + utc_minute

        # Per-symbol or global block windows
        sess_cfg = cfg.aggr_session_per_symbol.get(symbol, {})
        block_windows = sess_cfg.get("hard_block", cfg.aggr_session_block_windows)
        kill_zones = sess_cfg.get("kill", cfg.aggr_session_kill_zones)

        # Hard block windows (full entry prohibition)
        in_block = False
        for bh1, bm1, bh2, bm2 in block_windows:
            block_start = bh1 * 60 + bm1
            block_end = bh2 * 60 + bm2
            if block_start <= block_end:
                if block_start <= utc_total_min < block_end:
                    in_block = True
                    break
            else:  # overnight wrap (e.g. 23:00 - 02:00)
                if utc_total_min >= block_start or utc_total_min < block_end:
                    in_block = True
                    break

        if in_block:
            _session_state_cache[symbol] = ("block", time.time())
            log.debug("AGGR %s: SESSION BLOCK — UTC %02d:%02d inside block window, no entry",
                      symbol, utc_hour, utc_minute)
            return None

        in_quiet = any(start <= utc_hour < end for start, end in cfg.aggr_session_quiet_hours)
        in_kill = any(start <= utc_hour < end for start, end in kill_zones)
        if in_quiet:
            _session_state_cache[symbol] = ("quiet", time.time())
        elif in_kill:
            _session_state_cache[symbol] = ("boost", time.time())
        else:
            _session_state_cache[symbol] = (None, time.time())
    else:
        _session_state_cache[symbol] = (None, time.time())

    # Trend gate: require 5m AND 15m aligned (aggr_require_both_trends) or at least one (legacy)
    require_both = getattr(cfg, "aggr_require_both_trends", True)
    if require_both:
        if direction == "long" and (trend_5m != "up" or htf_trend != "up"):
            log.debug("AGGR %s: Buy blocked — need BOTH 5M and 15M up (5M=%s, 15M=%s)", symbol, trend_5m or "flat", htf_trend or "flat")
            return None
        if direction == "short" and (trend_5m != "down" or htf_trend != "down"):
            log.debug("AGGR %s: Sell blocked — need BOTH 5M and 15M down (5M=%s, 15M=%s)", symbol, trend_5m or "flat", htf_trend or "flat")
            return None
    else:
        if direction == "long" and trend_5m != "up" and htf_trend != "up":
            log.debug("AGGR %s: Buy blocked — no uptrend (5M=%s, 15M=%s)", symbol, trend_5m or "flat", htf_trend or "flat")
            return None
        if direction == "short" and trend_5m != "down" and htf_trend != "down":
            log.debug("AGGR %s: Sell blocked — no downtrend (5M=%s, 15M=%s)", symbol, trend_5m or "flat", htf_trend or "flat")
            return None

    # 1H trend filter — score bonus/penalty (not hard block)
    trend_1h = _get_1h_trend(symbol)
    # Per-symbol: hard block when 1H flat (both) or against direction (aggr_1h_block_enabled to restore)
    if cfg.aggr_1h_block_enabled and symbol in cfg.aggr_1h_block_symbols:
        if trend_1h is None:
            log.debug("AGGR %s: 1H block — flat (block both)", symbol)
            return None
        if (direction == "long" and trend_1h == "down") or (direction == "short" and trend_1h == "up"):
            log.debug("AGGR %s: 1H block — %s against 1H=%s", symbol, "Buy" if direction == "long" else "Sell", trend_1h)
            return None

    # Soft HTF block: only when 1H and 4H both against entry (long vs down/down, short vs up/up)
    if cfg.aggr_1h_4h_double_block_enabled and cfg.aggr_4h_trend_enabled:
        trend_4h_block = _get_4h_trend(symbol)
        if trend_1h and trend_4h_block:
            if direction == "long" and trend_1h == "down" and trend_4h_block == "down":
                log.debug("AGGR %s: 1H+4H double block — Buy vs bearish 1H+4H", symbol)
                return None
            if direction == "short" and trend_1h == "up" and trend_4h_block == "up":
                log.debug("AGGR %s: 1H+4H double block — Sell vs bullish 1H+4H", symbol)
                return None

    # 4H penalty (no block): Sell if 4H up, Buy if 4H down
    if cfg.aggr_4h_trend_enabled:
        trend_4h = _get_4h_trend(symbol)
        if trend_4h:
            if (direction == "short" and trend_4h == "up") or (direction == "long" and trend_4h == "down"):
                penalty = cfg.aggr_4h_against_penalty
                score -= penalty
                score_parts.append(f"4H-{penalty}")

    # 1D penalty (no block): Sell if 1D up, Buy if 1D down
    if cfg.aggr_1d_trend_enabled:
        trend_1d = _get_1d_trend(symbol)
        if trend_1d:
            if (direction == "short" and trend_1d == "up") or (direction == "long" and trend_1d == "down"):
                penalty = cfg.aggr_1d_against_penalty
                score -= penalty
                score_parts.append(f"1D-{penalty}")

    # Impulse exhaustion filter: block late entries after extended 1H moves
    if cfg.aggr_impulse_enabled:
        impulse_reason = _check_impulse_exhaustion(symbol, direction)
        if impulse_reason:
            log.info("AGGR %s: %s", symbol, impulse_reason)
            return None

    # Funding block: high funding blocks Sell, low funding blocks Buy
    if cfg.aggr_funding_enabled:
        funding = _get_funding_cached(symbol)
        if funding > cfg.aggr_funding_block_long and direction == "short":
            log.debug("AGGR %s: funding block — funding %.4f > %.4f blocks Sell", symbol, funding, cfg.aggr_funding_block_long)
            return None
        if funding < cfg.aggr_funding_block_short and direction == "long":
            log.debug("AGGR %s: funding block — funding %.4f < %.4f blocks Buy", symbol, funding, cfg.aggr_funding_block_short)
            return None

    if (direction == "long" and trend_1h == "up") or \
       (direction == "short" and trend_1h == "down"):
        score += 15
        score_parts.append("1H+15")
    elif (direction == "long" and trend_1h == "down") or \
         (direction == "short" and trend_1h == "up"):
        score -= 20
        score_parts.append("1H-20")

    # Min score: 80 when 5m/15m aligned, 90 when either is adverse (counter)
    if direction == "long":
        adverse = (trend_5m == "down") or (htf_trend == "down")
    else:
        adverse = (trend_5m == "up") or (htf_trend == "up")
    effective_min = cfg.aggr_min_score_adverse if adverse else cfg.aggr_min_score_aligned

    # Per-symbol min_score override (replaces aligned/adverse for this symbol)
    side_key = "Buy" if direction == "long" else "Sell"
    per_sym = cfg.aggr_min_score_per_symbol.get(symbol, {})
    per_sym_min = per_sym.get(side_key) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min

    # Session adjustment to effective_min
    sess = _session_state_cache.get(symbol, (None, 0))[0]
    if sess == "quiet":
        effective_min += cfg.aggr_session_quiet_score_penalty
    elif sess == "boost":
        effective_min = max(50, effective_min - cfg.aggr_session_kill_zone_score_bonus)

    if score < effective_min:
        log.debug("AGGR %s: score %d < %d%s, skipping", symbol, score, effective_min, f" (session={sess})" if sess else "")
        return None

    # --- ATR-based dynamic SL/TP (from entry TF) ---
    atr_val = df["atr"].iloc[idx] if "atr" in df.columns and df["atr"].iloc[idx] == df["atr"].iloc[idx] else 0

    if atr_val > 0:
        sl_dist = atr_val * cfg.aggr_sl_atr_mult
        tp_dist = atr_val * cfg.aggr_tp_atr_mult
        sl_pct = sl_dist / close * 100
        tp_pct = tp_dist / close * 100
        sl_pct = max(cfg.aggr_sl_min_pct, min(cfg.aggr_sl_max_pct, sl_pct))
        tp_pct = max(cfg.aggr_tp_min_pct, min(cfg.aggr_tp_max_pct, tp_pct))
        sl_dist = close * (sl_pct / 100)
        tp_dist = close * (tp_pct / 100)
    else:
        sl_dist = close * (cfg.aggr_sl_pct / 100)
        tp_dist = close * (cfg.aggr_tp_pct / 100)
        sl_pct = cfg.aggr_sl_pct
        tp_pct = cfg.aggr_tp_pct

    if direction == "long":
        side = "Buy"
        sl_price = close - sl_dist
        tp_price = close + tp_dist
    else:
        side = "Sell"
        sl_price = close + sl_dist
        tp_price = close - tp_dist

    # Swing SL: push SL behind N-candle low/high if further from entry
    if cfg.aggr_swing_sl_enabled and len(df) > cfg.aggr_swing_sl_candles:
        n = cfg.aggr_swing_sl_candles
        buf = close * (cfg.aggr_swing_sl_buffer_pct / 100)
        if direction == "long":
            swing_low = df["low"].iloc[idx - n:idx].min()
            swing_sl = swing_low - buf
            if swing_sl < sl_price:
                sl_price = max(swing_sl, close * (1 - cfg.aggr_sl_max_pct / 100))
        else:
            swing_high = df["high"].iloc[idx - n:idx].max()
            swing_sl = swing_high + buf
            if swing_sl > sl_price:
                sl_price = min(swing_sl, close * (1 + cfg.aggr_sl_max_pct / 100))
        sl_pct = abs(sl_price - close) / close * 100

    log.info(
        "AGGR SIGNAL %s %s @ %.4f | score=%d | SL %.4f (%.2f%%) | TP %.4f (%.2f%%) | RSI %.1f | ATR %.4f | 5M %s | 15M %s | 1H %s",
        side, symbol, close, score, sl_price, sl_pct, tp_price, tp_pct, rsi,
        atr_val, trend_5m or "flat", htf_trend or "flat", trend_1h or "flat",
    )
    return {
        "side": side,
        "entry_price": close,
        "sl_price": sl_price,
        "tp_price": tp_price,
        "sl_pct": sl_pct,
        "tp_pct": tp_pct,
        "rsi": rsi,
        "score": score,
        "atr": atr_val,
    }


# ---------------------------------------------------------------------------
# Virtual balance: base $250 + cumulative bot PnL (ignores demo balance)
# ---------------------------------------------------------------------------
def _get_virtual_balance() -> float:
    """Return aggr_base_balance + total PnL earned by the bot."""
    stats = get_stats(trend_filter="aggr")
    pnl = stats.total_pnl_usd if stats and stats.total > 0 else 0.0
    return max(cfg.aggr_base_balance, cfg.aggr_base_balance + pnl)


# ---------------------------------------------------------------------------
# Position qty calculation for fixed USD size
# ---------------------------------------------------------------------------
def _calc_qty(symbol: str, entry_price: float, virtual_balance: float = 0.0) -> float:
    """Calculate qty with dynamic sizing based on virtual balance growth."""
    base_usd = cfg.aggr_position_per_symbol.get(symbol) or cfg.aggr_position_usd
    position_usd = base_usd
    if virtual_balance > 0 and cfg.aggr_base_balance > 0:
        position_usd = base_usd * (virtual_balance / cfg.aggr_base_balance)
        position_usd = max(base_usd, min(position_usd, virtual_balance * cfg.aggr_max_position_pct))

    notional = position_usd * cfg.aggr_leverage
    qty = notional / entry_price
    from bybit_bot.order_manager import _get_lot_filters
    qty_step, _, min_qty = _get_lot_filters(symbol)
    qty = round_qty(qty, qty_step)
    if qty < min_qty:
        qty = min_qty
    return qty


# ---------------------------------------------------------------------------
# Get ticker price (fast, single API call)
# ---------------------------------------------------------------------------
def _get_ticker_price(symbol: str) -> Optional[float]:
    try:
        session = get_session()
        resp = session.get_tickers(category=cfg.category, symbol=symbol)
        tickers = resp["result"]["list"]
        if tickers:
            return float(tickers[0].get("markPrice") or tickers[0].get("lastPrice", 0))
    except Exception as e:
        log.warning("Failed to get ticker for %s: %s", symbol, e)
    return None


def _get_all_ticker_prices(symbols: list[str]) -> dict[str, float]:
    """Batch fetch prices for all symbols (single API call)."""
    prices: dict[str, float] = {}
    try:
        session = get_session()
        resp = session.get_tickers(category=cfg.category)
        for t in resp["result"]["list"]:
            sym = t["symbol"]
            if sym in symbols:
                prices[sym] = float(t.get("markPrice") or t.get("lastPrice", 0))
    except Exception as e:
        log.warning("Failed to fetch ticker prices: %s", e)
    return prices


# ---------------------------------------------------------------------------
# Position monitor — called every 10s
# ---------------------------------------------------------------------------
def _monitor_positions(
    positions: dict[str, AggrPosition],
    sl_timestamps_per_sym: dict[str, list[float]] | None = None,
    consecutive_losses_ref: list[int] | None = None,
    symbol_cooldowns: dict[str, float] | None = None,
) -> tuple[list[str], dict[str, float]]:
    """Check exit conditions for all open positions. Returns (closed_symbols, fresh_prices)."""
    if not positions:
        return [], {}

    symbols = list(positions.keys())
    prices = _get_all_ticker_prices(symbols)
    closed: list[str] = []

    for symbol, pos in list(positions.items()):
        price = prices.get(symbol)
        if price is None or price <= 0:
            continue

        held_seconds = time.time() - pos.open_time
        held_minutes = held_seconds / 60

        if pos.side == "Buy":
            pnl_pct = (price - pos.entry_price) / pos.entry_price * 100
        else:
            pnl_pct = (pos.entry_price - price) / pos.entry_price * 100

        leveraged_pnl = pnl_pct * cfg.aggr_leverage
        pnl_usd = pnl_pct / 100 * pos.entry_price * pos.qty
        min_profit = pos.min_profit_usd
        close_reason = None

        # 1. TP hit (price-based, works with dynamic ATR levels)
        if (pos.side == "Buy" and price >= pos.tp_price) or \
           (pos.side == "Sell" and price <= pos.tp_price):
            close_reason = "TP"

        # 2. SL hit (price-based, exchange SL is also set)
        elif (pos.side == "Buy" and price <= pos.sl_price) or \
             (pos.side == "Sell" and price >= pos.sl_price):
            close_reason = "SL"

        # 3. Force close on max hold — only if profit covers commissions
        elif held_minutes >= cfg.aggr_max_hold_minutes and pnl_usd >= min_profit:
            close_reason = "TIMEOUT"

        # 4. Tiered stale profit: close based on how much of TP distance is captured
        elif pnl_usd >= min_profit:
            tp_dist_usd = abs(pos.tp_price - pos.entry_price) * pos.qty
            if tp_dist_usd > 0:
                tp_captured = pnl_usd / tp_dist_usd
            else:
                tp_captured = 1.0
            if held_minutes >= cfg.aggr_stale_tier1_minutes and tp_captured >= cfg.aggr_stale_tier1_tp_pct:
                close_reason = "STALE_T1"
            elif held_minutes >= cfg.aggr_stale_tier2_minutes and tp_captured >= cfg.aggr_stale_tier2_tp_pct:
                close_reason = "STALE_T2"
            elif (
                held_minutes >= cfg.aggr_stale_tier3_minutes
                and pos.trail_level <= 1
                and pnl_pct > cfg.aggr_stale_tier3_min_pnl_pct
            ):
                # T3: min hold + min price move % — avoid closing tiny profits after long wait
                close_reason = "STALE_T3"

        # 5. Near-TP stall detector: peak PnL watermark tracking + drawdown close
        if close_reason is None and cfg.aggr_stall_close_enabled:
            if pnl_usd > pos.peak_pnl_usd:
                pos.peak_pnl_usd = pnl_usd
            tp_dist_usd = abs(pos.tp_price - pos.entry_price) * pos.qty
            if tp_dist_usd > 0 and pos.peak_pnl_usd > 0:
                peak_tp_frac = pos.peak_pnl_usd / tp_dist_usd
                drawdown_from_peak = pos.peak_pnl_usd - pnl_usd
                drawdown_frac = drawdown_from_peak / tp_dist_usd
                if peak_tp_frac >= cfg.aggr_stall_min_tp_captured and drawdown_frac >= cfg.aggr_stall_drawdown_pct:
                    close_reason = "STALL"
                    log.info(
                        "AGGR STALL %s: peak=%.0f%% TP, now=%.0f%% TP, drawdown=%.0f%% of TP dist",
                        symbol, peak_tp_frac * 100, (pnl_usd / tp_dist_usd) * 100, drawdown_frac * 100,
                    )

        if close_reason:
            log.info(
                "AGGR CLOSE %s %s | reason=%s | est.PnL=%.2f%% ($%.2f) | held=%.1fm",
                pos.side, symbol, close_reason, leveraged_pnl, pnl_usd, held_minutes,
            )
            fill = close_position(symbol, pos.side, pos.qty)
            if fill:
                real_exit = fill.get("avgPrice", 0) or price
                real_pnl = fill.get("closedPnl", 0)
                if real_pnl == 0 and real_exit > 0:
                    if pos.side == "Buy":
                        real_pnl = (real_exit - pos.entry_price) * pos.qty
                    else:
                        real_pnl = (pos.entry_price - real_exit) * pos.qty
                real_pct = real_pnl / pos.notional * 100 if pos.notional > 0 else 0
                log.info(
                    "AGGR FILL %s %s | fillPrice=%.6f | realPnL=$%.4f (%.2f%%)",
                    pos.side, symbol, real_exit, real_pnl, real_pct,
                )
                record_close(
                    symbol=symbol,
                    side=pos.side,
                    exit_price=real_exit,
                    pnl_usd=real_pnl,
                    pnl_pct=real_pct,
                    closed_by=f"aggr_{close_reason}",
                    journal_id=pos.journal_id,
                )
                closed.append(symbol)
                if close_reason == "SL" and sl_timestamps_per_sym is not None:
                    sl_timestamps_per_sym.setdefault(symbol, []).append(time.time())
                if real_pnl < 0:
                    if consecutive_losses_ref is not None:
                        consecutive_losses_ref[0] += 1
                    if symbol_cooldowns is not None:
                        symbol_cooldowns[symbol] = time.time() + cfg.aggr_symbol_cooldown_sec
                elif consecutive_losses_ref is not None:
                    consecutive_losses_ref[0] = 0
            else:
                from bybit_bot.order_manager import _check_position_exists
                if _check_position_exists(symbol) is None:
                    real = get_exchange_closed_pnl(symbol)
                    if real:
                        pnl_usd = real["closedPnl"]
                        price = real["avgExitPrice"] if real["avgExitPrice"] > 0 else price
                        leveraged_pnl = pnl_usd / pos.notional * 100 if pos.notional > 0 else leveraged_pnl
                    log.info("AGGR %s: position gone (SL/TP) — real PnL $%.4f @ %.4f", symbol, pnl_usd, price)
                    if pnl_usd < 0:
                        if consecutive_losses_ref is not None:
                            consecutive_losses_ref[0] += 1
                        if symbol_cooldowns is not None:
                            symbol_cooldowns[symbol] = time.time() + cfg.aggr_symbol_cooldown_sec
                    elif consecutive_losses_ref is not None:
                        consecutive_losses_ref[0] = 0
                    record_close(
                        symbol=symbol,
                        side=pos.side,
                        exit_price=price,
                        pnl_usd=pnl_usd,
                        pnl_pct=leveraged_pnl,
                        closed_by="exchange_sl_tp",
                        journal_id=pos.journal_id,
                    )
                    closed.append(symbol)
            continue

        # --- Periodic exchange sync: verify position still exists ---
        if held_minutes > 2:
            from bybit_bot.order_manager import _check_position_exists
            if _check_position_exists(symbol) is None:
                real = get_exchange_closed_pnl(symbol, since_seconds=int(held_seconds) + 60)
                if real:
                    pnl_usd = real["closedPnl"]
                    price = real["avgExitPrice"] if real["avgExitPrice"] > 0 else price
                    leveraged_pnl = pnl_usd / pos.notional * 100 if pos.notional > 0 else leveraged_pnl
                log.info("AGGR %s: position gone from exchange (held %.1fm) — real PnL $%.4f", symbol, held_minutes, pnl_usd)
                record_close(
                    symbol=symbol,
                    side=pos.side,
                    exit_price=price,
                    pnl_usd=pnl_usd,
                    pnl_pct=leveraged_pnl,
                    closed_by="exchange_sl_tp",
                    journal_id=pos.journal_id,
                )
                closed.append(symbol)
                continue

        # --- ATR-based progressive trailing ---
        atr = pos.atr_at_entry if pos.atr_at_entry > 0 else pos.entry_price * 0.003
        be_threshold_pct = (atr * cfg.aggr_trail_be_atr_mult) / pos.entry_price * 100

        # Step 1: Move SL to breakeven + min profit (BE hit = exit at 0+, better small profit)
        # Bybit API: Buy SL must be < MarkPrice, Sell SL must be > MarkPrice — wait for price to move
        if not pos.breakeven_moved:
            # BE only when profit >= 0.5× ATR (or min 0.25%) — no "5 min in profit" trigger
            min_profit_for_be = max(0.25, be_threshold_pct)
            should_be = pnl_pct >= min_profit_for_be
            if should_be:
                fee_buffer = pos.fee_usd / pos.qty if pos.qty > 0 else 0
                min_profit_pct = getattr(cfg, "aggr_be_min_profit_pct", 0.15) / 100
                min_profit_dist = pos.entry_price * min_profit_pct
                buffer = max(fee_buffer, min_profit_dist)
                if pos.side == "Buy":
                    new_sl = pos.entry_price + buffer
                else:
                    new_sl = pos.entry_price - buffer
                # Bybit: Buy SL < mark, Sell SL > mark — skip if price hasn't moved enough, retry next cycle
                be_invalid = (pos.side == "Buy" and new_sl >= price) or (pos.side == "Sell" and new_sl <= price)
                if be_invalid:
                    log.debug("AGGR %s: BE wait — need mark %s %.4f for new_sl=%.4f (Bybit: Buy SL<mark, Sell SL>mark)", symbol, ">" if pos.side == "Buy" else "<", new_sl, new_sl)
                elif modify_sl_tp(symbol, pos.side, sl_price=new_sl, qty=pos.qty):
                    # #region agent log
                    _dbg_log("aggressive.py:BE_move", "SL moved to BE", {"symbol": symbol, "side": pos.side, "old_sl": pos.sl_price, "new_sl": new_sl, "entry": pos.entry_price, "qty": pos.qty}, "B")
                    # #endregion
                    pos.sl_price = new_sl
                    pos.breakeven_moved = True
                    pos.trail_level = 1
                    be_pct = buffer / pos.entry_price * 100
                    log.info("AGGR TRAIL %s → BE+%.2f%% (SL=%.4f, profit %.2f%%)", symbol, be_pct, new_sl, pnl_pct)

        # Step 2+: Progressive trailing — lock in profit as price moves further
        # Same Bybit constraint: Buy SL < mark, Sell SL > mark
        if pos.breakeven_moved and pos.atr_at_entry > 0:
            step_size = atr * cfg.aggr_trail_step_atr_mult
            profit_dist = pnl_pct / 100 * pos.entry_price
            steps_possible = int(profit_dist / step_size) if step_size > 0 else 0
            if steps_possible > pos.trail_level:
                trail_offset = step_size * (steps_possible - 1)
                if pos.side == "Buy":
                    new_sl = pos.entry_price + trail_offset
                else:
                    new_sl = pos.entry_price - trail_offset
                trail_invalid = (pos.side == "Buy" and new_sl >= price) or (pos.side == "Sell" and new_sl <= price)
                # Prevent moving SL backward (e.g. step_size < BE buffer → would lock less profit)
                if pos.side == "Buy" and new_sl < pos.sl_price:
                    trail_invalid = True
                    # #region agent log
                    _dbg_log("aggressive.py:trail_backward", "Would move SL backward (Buy)", {"symbol": symbol, "old_sl": pos.sl_price, "new_sl": new_sl, "step_size": step_size}, "E")
                    # #endregion
                elif pos.side == "Sell" and new_sl > pos.sl_price:
                    trail_invalid = True
                    # #region agent log
                    _dbg_log("aggressive.py:trail_backward", "Would move SL backward (Sell)", {"symbol": symbol, "old_sl": pos.sl_price, "new_sl": new_sl, "step_size": step_size}, "E")
                    # #endregion
                if not trail_invalid and modify_sl_tp(symbol, pos.side, sl_price=new_sl, qty=pos.qty):
                    # #region agent log
                    _dbg_log("aggressive.py:trail_move", "Progressive trail SL", {"symbol": symbol, "side": pos.side, "old_sl": pos.sl_price, "new_sl": new_sl, "steps": steps_possible, "entry": pos.entry_price}, "C")
                    # #endregion
                    pos.sl_price = new_sl
                    pos.trail_level = steps_possible
                    locked_pct = trail_offset / pos.entry_price * 100
                    log.info("AGGR TRAIL %s step %d → SL %.4f (locked %.2f%%)", symbol, steps_possible, new_sl, locked_pct)

    return closed, prices


# ---------------------------------------------------------------------------
# Sync existing positions from exchange on startup
# ---------------------------------------------------------------------------
def _sync_positions_on_startup(positions: dict[str, AggrPosition]) -> None:
    """Load any existing positions from the exchange into the tracker."""
    session = get_session()
    try:
        resp = session.get_positions(category=cfg.category, settleCoin="USDT")
        for pos_data in resp["result"]["list"]:
            symbol = pos_data.get("symbol", "")
            size = float(pos_data.get("size", 0))
            if size <= 0 or symbol not in cfg.aggr_pairs:
                continue

            side = pos_data.get("side", "")
            entry_price = float(pos_data.get("avgPrice") or 0)
            sl = float(pos_data.get("stopLoss") or 0)
            tp = float(pos_data.get("takeProfit") or 0)
            created = float(pos_data.get("createdTime", 0)) / 1000

            if entry_price <= 0:
                continue

            if sl <= 0:
                sl_dist = entry_price * (cfg.aggr_sl_pct / 100)
                sl = entry_price - sl_dist if side == "Buy" else entry_price + sl_dist
            if tp <= 0:
                tp_dist = entry_price * (cfg.aggr_tp_pct / 100)
                tp = entry_price + tp_dist if side == "Buy" else entry_price - tp_dist

            journal_id = record_open(
                symbol=symbol,
                side=side,
                entry_price=entry_price,
                qty=size,
                trend_direction="aggr_sync",
            )
            positions[symbol] = AggrPosition(
                symbol=symbol,
                side=side,
                qty=size,
                entry_price=entry_price,
                sl_price=sl,
                tp_price=tp,
                open_time=created if created > 0 else time.time(),
                journal_id=journal_id,
            )
            log.info(
                "SYNC %s %s qty=%.6f @ %.4f (SL=%.4f TP=%.4f) journal=#%d",
                side, symbol, size, entry_price, sl, tp, journal_id,
            )
    except Exception as e:
        log.error("Failed to sync positions on startup: %s", e)

    if positions:
        log.info("Synced %d existing position(s) from exchange", len(positions))
    else:
        log.info("No existing positions found on exchange")


# ---------------------------------------------------------------------------
# Aggressive main loop
# ---------------------------------------------------------------------------
def aggressive_main_loop() -> None:
    setup_logging()

    # === PID lock: prevent multiple bot instances ===
    pid_file = Path(cfg.log_dir) / "bot.pid"
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    if pid_file.exists():
        old_pid = int(pid_file.read_text().strip())
        import psutil
        if psutil.pid_exists(old_pid):
            try:
                proc = psutil.Process(old_pid)
                if "python" in proc.name().lower():
                    log.error(
                        "ANOTHER BOT INSTANCE ALREADY RUNNING (PID %d, started %s). Exiting.",
                        old_pid, proc.create_time(),
                    )
                    sys.exit(1)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    pid_file.write_text(str(os.getpid()))
    import atexit
    atexit.register(lambda: pid_file.unlink(missing_ok=True))

    log.info("=== AGGRESSIVE SCALPING MODE === (PID %d)", os.getpid())
    log.info(
        "Pairs: %s | Leverage: %dx | Position: $%.0f | R:R 1:%.0f | Max pos: %d",
        ", ".join(cfg.aggr_pairs), cfg.aggr_leverage, cfg.aggr_position_usd,
        cfg.aggr_tp_atr_mult / cfg.aggr_sl_atr_mult, cfg.aggr_max_positions,
    )
    log.info(
        "Scan: %ds | Monitor: %ds | Max hold: %.0fm | Stale T1/T2/T3: %.0f/%.0f/%.0fm | 1H filter: %s | Chop: %s",
        cfg.aggr_scan_interval, cfg.aggr_monitor_interval,
        cfg.aggr_max_hold_minutes,
        cfg.aggr_stale_tier1_minutes, cfg.aggr_stale_tier2_minutes, cfg.aggr_stale_tier3_minutes,
        "ON" if cfg.aggr_1h_trend_enabled else "OFF",
        "ON" if cfg.aggr_chop_filter_enabled else "OFF",
    )

    if not cfg.api_key or not cfg.api_secret:
        log.error("API keys not configured!")
        sys.exit(1)

    _signal.signal(_signal.SIGINT, _shutdown)
    _signal.signal(_signal.SIGTERM, _shutdown)

    ws = WsClient()
    ws_closed_symbols: set[str] = set()

    def _on_ws_position(msg):
        try:
            data = msg.get("data", []) if isinstance(msg, dict) else []
            for pos_data in data:
                sym = pos_data.get("symbol", "")
                size = float(pos_data.get("size", 0))
                if size == 0 and sym in cfg.aggr_pairs:
                    ws_closed_symbols.add(sym)
                    log.info("WS: position CLOSED on exchange — %s", sym)
        except Exception as e:
            log.debug("WS position parse: %s", e)

    try:
        ws.connect_private()
        ws.subscribe_positions(_on_ws_position)
        ws.subscribe_orders(lambda msg: log.debug("WS order: %s", msg))
    except Exception as e:
        log.warning("WebSocket failed (non-critical): %s", e)

    # Set leverage for all pairs
    for pair in cfg.aggr_pairs:
        _set_aggressive_leverage(pair)

    # Sync existing positions from exchange on startup
    positions: dict[str, AggrPosition] = {}
    _sync_positions_on_startup(positions)

    last_scan = 0.0
    last_monitor = 0.0
    sl_timestamps_per_sym: dict[str, list[float]] = {s: [] for s in cfg.aggr_pairs}
    cb_pause_until: dict[str, float] = {s: 0.0 for s in cfg.aggr_pairs}
    cb_current_pause: dict[str, int] = {s: cfg.aggr_cb_pause_sec for s in cfg.aggr_pairs}
    cb_total_duration: dict[str, float] = {s: 0.0 for s in cfg.aggr_pairs}
    consecutive_losses: int = 0
    symbol_cooldowns: dict[str, float] = {}  # symbol -> cooldown_until timestamp
    _recorded_closes: set[str] = set()  # deduplicate close recordings
    mark_prices: dict[str, float] = {}
    virtual_balance: float = cfg.aggr_base_balance

    # Start web dashboard if enabled
    if cfg.web_dashboard_enabled:
        from bybit_bot.web_server import hub, start_server, set_bot_callbacks
        hub.bot_running = True

        def _stop_bot():
            global _running
            _running = False
            hub.bot_running = False

        def _start_bot():
            hub.bot_running = True

        set_bot_callbacks(start_fn=_start_bot, stop_fn=_stop_bot)
        start_server()

    log.info("Aggressive bot ready. Entering main loop.")

    while _running:
        try:
            now = time.time()

            # WS-detected closures: instantly remove positions closed by exchange
            if ws_closed_symbols:
                for sym in list(ws_closed_symbols):
                    if sym in positions:
                        pos = positions[sym]
                        dedup_key = f"{sym}_{pos.open_time:.0f}"
                        if dedup_key in _recorded_closes:
                            positions.pop(sym, None)
                            continue
                        time.sleep(0.8)
                        r_pnl = 0.0
                        r_exit = 0.0
                        for _attempt in range(3):
                            real = get_exchange_closed_pnl(sym)
                            if real and real["avgExitPrice"] > 0:
                                r_pnl = real["closedPnl"]
                                r_exit = real["avgExitPrice"]
                                break
                            time.sleep(0.5)
                        if r_exit <= 0:
                            price = _get_ticker_price(sym) or pos.entry_price
                            if pos.side == "Buy":
                                r_pnl = (price - pos.entry_price) * pos.qty
                            else:
                                r_pnl = (pos.entry_price - price) * pos.qty
                            r_exit = price
                        r_pct = r_pnl / pos.notional * 100 if pos.notional > 0 else 0
                        held_m = (time.time() - pos.open_time) / 60
                        log.info("WS CLOSE %s %s | PnL=$%.4f @ %.4f | held=%.1fm", pos.side, sym, r_pnl, r_exit, held_m)
                        record_close(symbol=sym, side=pos.side, exit_price=r_exit, pnl_usd=r_pnl, pnl_pct=r_pct, closed_by="exchange_sl_tp", journal_id=pos.journal_id)
                        _recorded_closes.add(dedup_key)
                        positions.pop(sym, None)
                        if r_pnl < 0:
                            sl_timestamps_per_sym.setdefault(sym, []).append(time.time())
                            consecutive_losses += 1
                            symbol_cooldowns[sym] = time.time() + cfg.aggr_symbol_cooldown_sec
                            log.info("COOLDOWN %s for %ds (loss streak: %d)", sym, cfg.aggr_symbol_cooldown_sec, consecutive_losses)
                        else:
                            consecutive_losses = 0
                ws_closed_symbols.clear()

            # Force close from UI
            if cfg.web_dashboard_enabled:
                from bybit_bot.web_server import hub
                sym = hub.force_close_request
                if sym and sym in positions:
                    hub.force_close_request = None
                    pos = positions[sym]
                    fill = close_position(sym, pos.side, pos.qty)
                    if fill:
                        r_pnl = fill.get("closedPnl", 0)
                        r_exit = fill.get("avgPrice", 0)
                        r_pct = r_pnl / pos.notional * 100 if pos.notional > 0 else 0
                        log.info("FORCE CLOSE %s %s | PnL=$%.4f @ %.4f", pos.side, sym, r_pnl, r_exit)
                        record_close(symbol=sym, side=pos.side, exit_price=r_exit, pnl_usd=r_pnl, pnl_pct=r_pct, closed_by="force_close", journal_id=pos.journal_id)
                        positions.pop(sym, None)
                        if r_pnl < 0:
                            sl_timestamps_per_sym.setdefault(sym, []).append(time.time())
                            consecutive_losses += 1
                            symbol_cooldowns[sym] = time.time() + cfg.aggr_symbol_cooldown_sec
                        else:
                            consecutive_losses = 0
                    else:
                        hub.force_close_request = sym  # retry next loop
                elif sym:
                    hub.force_close_request = None  # no position, clear request

            # MONITOR — every 1s (priority): check exits + refresh mark_prices
            consec_ref = [consecutive_losses]
            if now - last_monitor >= cfg.aggr_monitor_interval:
                if positions:
                    closed, fresh_prices = _monitor_positions(positions, sl_timestamps_per_sym, consec_ref, symbol_cooldowns)
                    consecutive_losses = consec_ref[0]
                    for sym in closed:
                        positions.pop(sym, None)
                    if fresh_prices:
                        mark_prices.update(fresh_prices)
                last_monitor = now

            # SCAN — every 30s
            if now - last_scan >= cfg.aggr_scan_interval:
                balance = get_wallet_balance()
                virtual_balance = _get_virtual_balance()

                # Per-symbol circuit breaker: expire old SL timestamps & check triggers
                cb_active_symbols: set[str] = set()

                # Drawdown circuit breaker: daily 3%, session 2%
                ref_balance = max(virtual_balance, cfg.aggr_base_balance, 1.0)
                import datetime as _dt
                _utc = _dt.datetime.now(_dt.timezone.utc)
                daily_start_ts = _dt.datetime(_utc.year, _utc.month, _utc.day, tzinfo=_dt.timezone.utc).timestamp()
                session_start_ts = now - cfg.aggr_session_window_hours * 3600
                daily_pnl = get_pnl_since("aggr", daily_start_ts)
                session_pnl = get_pnl_since("aggr", session_start_ts)
                if daily_pnl < -cfg.aggr_daily_drawdown_limit_pct / 100 * ref_balance:
                    log.warning(
                        "DRAWDOWN BREAKER: daily PnL $%.2f < -%.1f%% of balance — stopping new entries for today",
                        daily_pnl, cfg.aggr_daily_drawdown_limit_pct,
                    )
                    cb_active_symbols.update(cfg.aggr_pairs)
                elif session_pnl < -cfg.aggr_session_loss_limit_pct / 100 * ref_balance:
                    log.warning(
                        "DRAWDOWN BREAKER: session PnL $%.2f < -%.1f%% of balance — pausing new entries",
                        session_pnl, cfg.aggr_session_loss_limit_pct,
                    )
                    cb_active_symbols.update(cfg.aggr_pairs)

                # Consecutive loss hard stop — applies to ALL symbols
                if consecutive_losses >= cfg.aggr_max_consecutive_losses:
                    all_already_paused = all(now < cb_pause_until.get(s, 0) for s in cfg.aggr_pairs)
                    if all_already_paused:
                        for s in cfg.aggr_pairs:
                            cb_active_symbols.add(s)
                    else:
                        pause_dur = float(cfg.aggr_consecutive_loss_pause_sec)
                        log.warning(
                            "LOSS STREAK STOP: %d consecutive losses — hard stop %ds on ALL symbols",
                            consecutive_losses, cfg.aggr_consecutive_loss_pause_sec,
                        )
                        for s in cfg.aggr_pairs:
                            cb_total_duration[s] = pause_dur
                            cb_pause_until[s] = now + pause_dur
                            cb_current_pause[s] = cfg.aggr_cb_pause_sec
                            cb_active_symbols.add(s)
                        consecutive_losses = 0
                else:
                    for s in cfg.aggr_pairs:
                        sym_ts = sl_timestamps_per_sym.get(s, [])
                        sym_ts[:] = [t for t in sym_ts if now - t < cfg.aggr_cb_window_sec]

                        if now < cb_pause_until.get(s, 0):
                            cb_active_symbols.add(s)
                        elif len(sym_ts) >= cfg.aggr_cb_sl_count:
                            pause = cb_current_pause.get(s, cfg.aggr_cb_pause_sec)
                            cb_total_duration[s] = float(pause)
                            cb_pause_until[s] = now + float(pause)
                            sym_ts.clear()
                            log.warning(
                                "CIRCUIT BREAKER %s: %d SL in %ds — pausing %ds",
                                s, cfg.aggr_cb_sl_count, cfg.aggr_cb_window_sec, pause,
                            )
                            cb_current_pause[s] = min(
                                int(pause * cfg.aggr_cb_escalation_mult),
                                cfg.aggr_cb_max_pause_sec,
                            )
                            cb_active_symbols.add(s)

                for symbol in cfg.aggr_pairs:
                    if symbol in cb_active_symbols:
                        continue
                    if symbol in positions:
                        continue
                    if len(positions) >= cfg.aggr_max_positions:
                        break

                    # BTC/ETH mutex: only one of them open at a time
                    if symbol in cfg.aggr_btc_eth_doge_mutex:
                        other_in_pos = any(
                            s in positions for s in cfg.aggr_btc_eth_doge_mutex if s != symbol
                        )
                        if other_in_pos:
                            log.debug(
                                "AGGR %s: mutex — BTC/ETH already has open position, skipping",
                                symbol,
                            )
                            continue

                    # XAU/XAG mutex: only one of them open at a time
                    if symbol in cfg.aggr_xau_xag_mutex:
                        other_in_pos = any(
                            s in positions for s in cfg.aggr_xau_xag_mutex if s != symbol
                        )
                        if other_in_pos:
                            log.debug("AGGR %s: mutex — XAU/XAG already has open position, skipping", symbol)
                            continue

                    # Per-symbol cooldown after SL
                    if symbol in symbol_cooldowns and now < symbol_cooldowns[symbol]:
                        remaining_cd = symbol_cooldowns[symbol] - now
                        log.debug("AGGR %s: on cooldown (%.0fs left)", symbol, remaining_cd)
                        continue
                    elif symbol in symbol_cooldowns:
                        del symbol_cooldowns[symbol]

                    sig = _aggressive_signal(symbol)
                    if sig is None:
                        continue

                    # News/event filter: block around economic events
                    from bybit_bot.events import is_event_blocking
                    if is_event_blocking(symbol):
                        log.debug("AGGR %s: economic event block", symbol)
                        continue

                    # Score spike filter: skip if sharp change (wick/flash)
                    dir_key = "L" if sig["side"] == "Buy" else "S"
                    if _is_score_spike(symbol, sig["score"], dir_key):
                        log.debug(
                            "AGGR %s: score spike detected (score=%d) — skipping",
                            symbol, sig["score"],
                        )
                        continue

                    # Correlation limit: max N positions per direction (Buy/Sell separately)
                    limit = cfg.aggr_max_same_direction_buy if sig["side"] == "Buy" else cfg.aggr_max_same_direction_sell
                    same_dir = sum(
                        1 for p in positions.values() if p.side == sig["side"]
                    )
                    if same_dir >= limit:
                        log.debug(
                            "AGGR %s: correlation limit — %d/%d %s positions open, skipping",
                            symbol, same_dir, limit, sig["side"],
                        )
                        continue

                    qty = _calc_qty(symbol, sig["entry_price"], virtual_balance)
                    if qty <= 0:
                        continue

                    result = open_position(
                        symbol=symbol,
                        side=sig["side"],
                        qty=qty,
                        sl_price=sig["sl_price"],
                        tp_price=sig["tp_price"],
                        leverage=cfg.aggr_leverage,
                    )

                    if result is not None:
                        actual_entry = result["entry_price"] or sig["entry_price"]
                        actual_qty = result["qty"]

                        # Recalculate SL/TP from actual entry using signal's ATR-based %
                        sl_pct = sig.get("sl_pct", cfg.aggr_sl_pct)
                        tp_pct = sig.get("tp_pct", cfg.aggr_tp_pct)
                        sl_dist = actual_entry * (sl_pct / 100)
                        tp_dist = actual_entry * (tp_pct / 100)
                        if sig["side"] == "Buy":
                            sl_p = actual_entry - sl_dist
                            tp_p = actual_entry + tp_dist
                        else:
                            sl_p = actual_entry + sl_dist
                            tp_p = actual_entry - tp_dist

                        journal_id = record_open(
                            symbol=symbol,
                            side=sig["side"],
                            entry_price=actual_entry,
                            qty=actual_qty,
                            signal_strength=sig.get("score", 0) / 100.0,
                            rsi_at_entry=sig.get("rsi", 0),
                            trend_direction="aggr",
                        )

                        positions[symbol] = AggrPosition(
                            symbol=symbol,
                            side=sig["side"],
                            qty=actual_qty,
                            entry_price=actual_entry,
                            sl_price=sl_p,
                            tp_price=tp_p,
                            atr_at_entry=sig.get("atr", 0),
                            journal_id=journal_id,
                        )
                        log.info(
                            "AGGR OPENED %s %s qty=%.6f @ %.4f",
                            sig["side"], symbol, actual_qty, actual_entry,
                        )

                last_scan = time.time()

                # Refresh trend & impulse caches for all pairs (for dashboard display)
                for pair in cfg.aggr_pairs:
                    _get_5m_trend(pair)
                    _get_htf_trend(pair)
                    _get_1h_trend(pair)
                    _get_4h_trend(pair)
                    _get_1d_trend(pair)
                    _get_funding_cached(pair)
                    _check_impulse_exhaustion(pair, "long")  # pre-populate cache

                # Update score history for spike filter (next scan)
                for pair in cfg.aggr_pairs:
                    sc = _score_cache.get(pair)
                    if sc:
                        _score_prev[pair] = (sc[0], sc[1], time.time())

                # Safety sync: detect orphan positions on exchange not tracked by bot
                try:
                    session = get_session()
                    all_pos_resp = session.get_positions(category=cfg.category, settleCoin="USDT")
                    for pos_data in all_pos_resp["result"]["list"]:
                        sym = pos_data.get("symbol", "")
                        sz = float(pos_data.get("size", 0))
                        if sz > 0 and sym in cfg.aggr_pairs and sym not in positions:
                            side = pos_data.get("side", "")
                            ep = float(pos_data.get("avgPrice") or 0)
                            sl = float(pos_data.get("stopLoss") or 0)
                            tp = float(pos_data.get("takeProfit") or 0)
                            created = float(pos_data.get("createdTime", 0)) / 1000
                            if ep <= 0:
                                continue
                            if sl <= 0:
                                sl_d = ep * (cfg.aggr_sl_pct / 100)
                                sl = ep - sl_d if side == "Buy" else ep + sl_d
                            if tp <= 0:
                                tp_d = ep * (cfg.aggr_tp_pct / 100)
                                tp = ep + tp_d if side == "Buy" else ep - tp_d
                            j_id = record_open(symbol=sym, side=side, entry_price=ep, qty=sz, trend_direction="aggr_resync")
                            positions[sym] = AggrPosition(
                                symbol=sym, side=side, qty=sz,
                                entry_price=ep, sl_price=sl, tp_price=tp,
                                open_time=created if created > 0 else time.time(),
                                journal_id=j_id,
                            )
                            # #region agent log
                            _dbg_log("aggressive.py:resync", "RESYNC orphan from exchange", {"symbol": sym, "side": side, "sl": sl, "entry": ep, "qty": sz, "breakeven_moved": False}, "D")
                            # #endregion
                            log.warning("RESYNC: recovered orphan position %s %s qty=%.6f @ %.4f", side, sym, sz, ep)
                except Exception as e:
                    log.debug("Safety sync error: %s", e)

                # Dashboard — fetch prices for all pairs (not just open positions)
                all_symbols = list(set(cfg.aggr_pairs) | set(positions.keys()))
                mark_prices = _get_all_ticker_prices(all_symbols)
                stats = get_stats(trend_filter="aggr")
                _render_aggressive_dashboard(
                    balance=balance,
                    positions=positions,
                    mark_prices=mark_prices,
                    stats=stats,
                    cb_active_symbols=cb_active_symbols,
                    cb_pause_until=cb_pause_until,
                    virtual_balance=virtual_balance,
                    consecutive_losses=consecutive_losses,
                    symbol_cooldowns=symbol_cooldowns,
                )

                # Push state to web dashboard
                if cfg.web_dashboard_enabled:
                    from bybit_bot.web_server import hub
                    total_pnl = 0.0
                    pos_list = []
                    for pos in positions.values():
                        mark = mark_prices.get(pos.symbol, pos.entry_price)
                        if pos.side == "Buy":
                            pnl_pct = (mark - pos.entry_price) / pos.entry_price * 100 * cfg.aggr_leverage
                            pnl_usd = (mark - pos.entry_price) * pos.qty
                        else:
                            pnl_pct = (pos.entry_price - mark) / pos.entry_price * 100 * cfg.aggr_leverage
                            pnl_usd = (pos.entry_price - mark) * pos.qty
                        total_pnl += pnl_usd
                        fee_usd = pos.fee_usd
                        be_pnl_usd: float | None = None
                        if pos.breakeven_moved and pos.sl_price > 0:
                            if pos.side == "Buy":
                                be_pnl_usd = (pos.sl_price - pos.entry_price) * pos.qty - fee_usd
                            else:
                                be_pnl_usd = (pos.entry_price - pos.sl_price) * pos.qty - fee_usd
                        pos_list.append({
                            "symbol": pos.symbol,
                            "side": pos.side,
                            "qty": pos.qty,
                            "entryPrice": pos.entry_price,
                            "markPrice": mark,
                            "pnlPct": round(pnl_pct, 2),
                            "pnlUsd": round(pnl_usd, 4),
                            "heldMin": round((time.time() - pos.open_time) / 60, 1),
                            "slPct": round(abs(pos.sl_price - pos.entry_price) / pos.entry_price * 100, 2),
                            "tpPct": round(abs(pos.tp_price - pos.entry_price) / pos.entry_price * 100, 2),
                            "breakeven": pos.breakeven_moved,
                            "totalFeeUsd": round(fee_usd, 4),
                            "bePnlUsd": round(be_pnl_usd, 4) if be_pnl_usd is not None else None,
                        })

                    # Refresh session state for all pairs (time-based, same for all)
                    sess_state = _get_current_session_state()
                    for p in cfg.aggr_pairs:
                        _session_state_cache[p] = (sess_state, time.time())

                    pairs_list = []
                    for pair in cfg.aggr_pairs:
                        price = mark_prices.get(pair)
                        m5 = _5m_cache.get(pair, (None,))[0]
                        htf = _htf_cache.get(pair, (None,))[0]
                        h1 = _1h_cache.get(pair, (None,))[0]
                        h4 = _4h_cache.get(pair, (None,))[0]
                        h1d = _1d_cache.get(pair, (None,))[0]
                        funding = _get_funding_cached(pair)
                        sc = _score_cache.get(pair)
                        s_val, s_dir = sc if sc else (0, "-")
                        atr_ex = _atr_exhaustion_cache.get(pair, (False, 0))[0]
                        whale_st = _whale_state_cache.get(pair, (None, 0))[0]
                        sess_st = _session_state_cache.get(pair, (None, 0))[0]
                        rsi_val, _ = _rsi_cache.get(pair, (0.0, 0))
                        rsi_blocked_buy = (
                            rsi_val < cfg.aggr_rsi_long_min or rsi_val > cfg.aggr_rsi_long_max
                        )
                        rsi_blocked_sell = (
                            rsi_val < cfg.aggr_rsi_short_min or rsi_val > cfg.aggr_rsi_short_max
                        )
                        imp = _impulse_cache.get(pair, (None, None, 0))
                        imp_block_dir = imp[0]
                        imp_rsi_1h = imp[1]
                        impulse_blocked = False
                        if imp_block_dir is not None:
                            impulse_blocked = True
                        if imp_rsi_1h is not None:
                            if imp_rsi_1h >= cfg.aggr_impulse_1h_rsi_ob or imp_rsi_1h <= cfg.aggr_impulse_1h_rsi_os:
                                impulse_blocked = True
                        # All filters apply to all pairs (none disabled)
                        filter_disabled = {
                            "session": False,
                            "impulse": False,
                            "atrExhaustion": False,
                            "gate": False,
                            "rsi": False,
                        }
                        pairs_list.append({
                            "symbol": pair,
                            "inPosition": pair in positions,
                            "m5": m5 or "flat",
                            "htf": htf or "flat",
                            "h1": h1 or "flat",
                            "h4": h4 or "flat",
                            "h1d": h1d or "flat",
                            "funding": round(funding * 100, 4),  # as % for display
                            "h1Flat": h1 is None,
                            "score": s_val,
                            "scoreDir": s_dir,
                            "price": price,
                            "atrExhausted": atr_ex,
                            "whaleState": whale_st,
                            "sessionState": sess_st,
                            "rsiBlockedBuy": rsi_blocked_buy,
                            "rsiBlockedSell": rsi_blocked_sell,
                            "impulseBlocked": impulse_blocked,
                            "impulseRsi1h": round(imp_rsi_1h, 1) if imp_rsi_1h is not None else None,
                            "filterDisabled": filter_disabled,
                        })

                    stats_dict = {}
                    if stats and stats.total > 0:
                        stats_dict = {
                            "total": stats.total,
                            "wins": stats.wins,
                            "losses": stats.losses,
                            "winRate": round(stats.win_rate * 100, 1),
                            "totalPnl": round(stats.total_pnl_usd, 2),
                            "grossProfit": round(stats.gross_profit_usd, 2),
                            "grossLoss": round(stats.gross_loss_usd, 2),
                            "avgHoldMin": round(stats.avg_hold_seconds / 60, 1) if stats.avg_hold_seconds > 0 else 0,
                            "tradesBySymbol": get_trades_by_symbol(trend_filter="aggr"),
                            "tradesWlBySymbol": get_trades_wl_by_symbol(trend_filter="aggr"),
                            "tradesPerHour": get_trades_last_hour(trend_filter="aggr"),
                        }

                    cb_per_symbol = {}
                    for s in cfg.aggr_pairs:
                        remaining = max(0, cb_pause_until.get(s, 0) - now)
                        cd_remaining = max(0, symbol_cooldowns.get(s, 0) - now)
                        best_remaining = max(remaining, cd_remaining)
                        if best_remaining > 0:
                            best_total = cb_total_duration.get(s, 0) if remaining >= cd_remaining else float(cfg.aggr_symbol_cooldown_sec)
                            cb_per_symbol[s] = {
                                "remaining": round(best_remaining, 1),
                                "total": round(best_total, 1),
                            }

                    hub.update(
                        balance=virtual_balance,
                        positions=pos_list,
                        pairs_monitor=pairs_list,
                        stats=stats_dict,
                        cb_per_symbol=cb_per_symbol,
                        total_pnl=total_pnl,
                        last_scan_ts=last_scan,
                        last_monitor_ts=last_monitor,
                    )

            # Real-time position push (every loop ~1s, lightweight)
            if cfg.web_dashboard_enabled and mark_prices:
                from bybit_bot.web_server import hub
                rt_pnl = 0.0
                rt_pos = []
                for pos in positions.values():
                    mark = mark_prices.get(pos.symbol, pos.entry_price)
                    if pos.side == "Buy":
                        p_pct = (mark - pos.entry_price) / pos.entry_price * 100 * cfg.aggr_leverage
                        p_usd = (mark - pos.entry_price) * pos.qty
                    else:
                        p_pct = (pos.entry_price - mark) / pos.entry_price * 100 * cfg.aggr_leverage
                        p_usd = (pos.entry_price - mark) * pos.qty
                    rt_pnl += p_usd
                    fee_usd = pos.fee_usd
                    be_pnl_usd: float | None = None
                    if pos.breakeven_moved and pos.sl_price > 0:
                        if pos.side == "Buy":
                            be_pnl_usd = (pos.sl_price - pos.entry_price) * pos.qty - fee_usd
                        else:
                            be_pnl_usd = (pos.entry_price - pos.sl_price) * pos.qty - fee_usd
                        # #region agent log
                        _dbg_log("aggressive.py:be_pnl_rt", "BE PnL computed", {"symbol": pos.symbol, "side": pos.side, "sl_price": pos.sl_price, "entry_price": pos.entry_price, "qty": pos.qty, "fee_usd": fee_usd, "be_pnl_usd": be_pnl_usd}, "A")
                        # #endregion
                    rt_pos.append({
                        "symbol": pos.symbol,
                        "side": pos.side,
                        "qty": pos.qty,
                        "entryPrice": pos.entry_price,
                        "markPrice": mark,
                        "pnlPct": round(p_pct, 2),
                        "pnlUsd": round(p_usd, 4),
                        "heldMin": round((time.time() - pos.open_time) / 60, 1),
                        "slPct": round(abs(pos.sl_price - pos.entry_price) / pos.entry_price * 100, 2),
                        "tpPct": round(abs(pos.tp_price - pos.entry_price) / pos.entry_price * 100, 2),
                        "breakeven": pos.breakeven_moved,
                        "totalFeeUsd": round(fee_usd, 4),
                        "bePnlUsd": round(be_pnl_usd, 4) if be_pnl_usd is not None else None,
                    })
                hub.update_positions(rt_pos, rt_pnl, mark_prices)

        except Exception as e:
            log.exception("Aggressive loop error: %s", e)

        time.sleep(1)

    log.info("Aggressive bot shutting down...")
    if cfg.web_dashboard_enabled:
        from bybit_bot.web_server import hub
        hub.bot_running = False
    ws.close()
    log.info("Aggressive bot stopped.")


# ---------------------------------------------------------------------------
# Leverage helper (uses aggr_leverage instead of cfg.leverage)
# ---------------------------------------------------------------------------
def _set_aggressive_leverage(symbol: str) -> bool:
    session = get_session()
    lev = str(cfg.aggr_leverage)
    try:
        resp = session.set_leverage(
            category=cfg.category,
            symbol=symbol,
            buyLeverage=lev,
            sellLeverage=lev,
        )
        if resp.get("retCode") == 0:
            log.info("Aggressive leverage set to %sx for %s", lev, symbol)
            return True
    except Exception as e:
        err_str = str(e)
        if "110043" in err_str:
            log.debug("Leverage already %sx for %s", lev, symbol)
            return True
        log.error("Failed to set leverage for %s: %s", symbol, err_str[:120])
    return False


# ---------------------------------------------------------------------------
# Dashboard for aggressive mode
# ---------------------------------------------------------------------------
def _render_aggressive_dashboard(
    balance: float,
    positions: dict[str, AggrPosition],
    mark_prices: dict[str, float],
    stats,
    cb_active_symbols: set[str] | None = None,
    cb_pause_until: dict[str, float] | None = None,
    virtual_balance: float = 0,
    consecutive_losses: int = 0,
    symbol_cooldowns: dict[str, float] | None = None,
) -> None:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    console = Console()
    console.clear()

    def pnl_color(v: float) -> str:
        return "green" if v > 0 else ("red" if v < 0 else "white")

    total_pnl = 0.0
    for pos in positions.values():
        mark = mark_prices.get(pos.symbol, pos.entry_price)
        if pos.side == "Buy":
            total_pnl += (mark - pos.entry_price) * pos.qty
        else:
            total_pnl += (pos.entry_price - mark) * pos.qty

    mode = cfg.mode.upper()
    vb = virtual_balance if virtual_balance > 0 else cfg.aggr_base_balance
    header_parts = [
        ("AGGRESSIVE SCALP", "bold yellow"),
        (" | ", "dim"),
        (mode, "cyan"),
        (" | ", "dim"),
        (f"V.Bal: ${vb:.2f}", pnl_color(vb - cfg.aggr_base_balance)),
        (" | ", "dim"),
        ("PnL: ", "white"),
        (f"${total_pnl:+.2f}", pnl_color(total_pnl)),
        (" | ", "dim"),
        (f"Pos: {len(positions)}/{cfg.aggr_max_positions}", "white"),
    ]
    if cb_active_symbols:
        now_t = time.time()
        cb_strs = []
        for s in cb_active_symbols:
            rem = max(0, (cb_pause_until or {}).get(s, 0) - now_t)
            cb_strs.append(f"{s}:{rem:.0f}s")
        header_parts.extend([
            (" | ", "dim"),
            (f"CB [{', '.join(cb_strs)}]", "bold red"),
        ])
    if consecutive_losses > 0:
        header_parts.extend([
            (" | ", "dim"),
            (f"Streak: {consecutive_losses}L", "bold red" if consecutive_losses >= 3 else "yellow"),
        ])
    active_cds = []
    if symbol_cooldowns:
        now_t = time.time()
        active_cds = [f"{s}:{int(t - now_t)}s" for s, t in symbol_cooldowns.items() if t > now_t]
    if active_cds:
        header_parts.extend([
            (" | ", "dim"),
            (f"CD: {', '.join(active_cds)}", "yellow"),
        ])
    header = Text.assemble(*header_parts)
    console.print(Panel(header, title="Dashboard", border_style="yellow"))
    console.print()

    # Positions table
    pos_table = Table(title="Open Positions", expand=True)
    pos_table.add_column("Symbol", style="cyan")
    pos_table.add_column("Side")
    pos_table.add_column("Qty", justify="right")
    pos_table.add_column("Entry", justify="right")
    pos_table.add_column("Mark", justify="right")
    pos_table.add_column("PnL %", justify="right")
    pos_table.add_column("PnL $", justify="right")
    pos_table.add_column("Held", justify="right")
    pos_table.add_column("SL/TP", justify="center")
    pos_table.add_column("BE", justify="center")

    for pos in positions.values():
        mark = mark_prices.get(pos.symbol, pos.entry_price)
        if pos.side == "Buy":
            pnl_pct = (mark - pos.entry_price) / pos.entry_price * 100 * cfg.aggr_leverage
        else:
            pnl_pct = (pos.entry_price - mark) / pos.entry_price * 100 * cfg.aggr_leverage
        pnl_usd = (mark - pos.entry_price) * pos.qty if pos.side == "Buy" else (pos.entry_price - mark) * pos.qty
        held_min = (time.time() - pos.open_time) / 60
        side_style = "green" if pos.side == "Buy" else "red"
        sl_pct_display = abs(pos.sl_price - pos.entry_price) / pos.entry_price * 100
        tp_pct_display = abs(pos.tp_price - pos.entry_price) / pos.entry_price * 100

        pos_table.add_row(
            pos.symbol,
            Text(pos.side, style=side_style),
            f"{pos.qty:.6f}",
            f"{pos.entry_price:.2f}",
            f"{mark:.2f}",
            Text(f"{pnl_pct:+.2f}%", style=pnl_color(pnl_pct)),
            Text(f"${pnl_usd:+.2f}", style=pnl_color(pnl_usd)),
            f"{held_min:.1f}m",
            f"{sl_pct_display:.1f}/{tp_pct_display:.1f}",
            "Y" if pos.breakeven_moved else "-",
        )

    if not positions:
        pos_table.add_row("-", "-", "-", "-", "-", "-", "-", "-", "-", "-")

    console.print(pos_table)
    console.print()

    # Stats
    if stats and stats.total > 0:
        st = Table(title="Trade Statistics", expand=True)
        st.add_column("Metric", style="cyan")
        st.add_column("Value", justify="right")
        wr_style = "green" if stats.win_rate >= 0.5 else "red"
        st.add_row("Total trades", str(stats.total))
        st.add_row("Wins / Losses", f"{stats.wins} / {stats.losses}")
        st.add_row("Win rate", Text(f"{stats.win_rate:.1%}", style=wr_style))
        st.add_row("Sum wins", Text(f"${stats.gross_profit_usd:+.2f}", style="green"))
        st.add_row("Sum losses", Text(f"-${stats.gross_loss_usd:.2f}", style="red"))
        # total_pnl_usd from Bybit closedPnl — already net (fees included)
        st.add_row("Total PnL", Text(f"${stats.total_pnl_usd:+.2f}", style=pnl_color(stats.total_pnl_usd)))
        avg_hold_min = stats.avg_hold_seconds / 60 if stats.avg_hold_seconds > 0 else 0
        st.add_row("Avg hold", f"{avg_hold_min:.1f} min")
        console.print(st)
        console.print()

    # Pairs status with score
    pair_table = Table(title="Pairs Monitor", expand=True)
    pair_table.add_column("Pair", style="cyan")
    pair_table.add_column("Status")
    pair_table.add_column("5M", justify="center")
    pair_table.add_column("15M", justify="center")
    pair_table.add_column("1H", justify="center")
    pair_table.add_column("Score", justify="center")
    pair_table.add_column("Price", justify="right")

    def _trend_text(t: str | None) -> Text:
        if t == "up":
            return Text("UP", style="green")
        elif t == "down":
            return Text("DOWN", style="red")
        return Text("FLAT", style="dim")

    for pair in cfg.aggr_pairs:
        price = mark_prices.get(pair)
        if pair in positions:
            status = Text("IN POSITION", style="bold yellow")
        else:
            imp = _impulse_cache.get(pair, (None, None, 0))
            imp_active = imp[0] is not None or (imp[1] is not None and (imp[1] >= cfg.aggr_impulse_1h_rsi_ob or imp[1] <= cfg.aggr_impulse_1h_rsi_os))
            if imp_active:
                status = Text("IMPULSE BLK", style="bold magenta")
            else:
                status = Text("scanning", style="dim")
        m5 = _5m_cache.get(pair, (None,))[0]
        htf = _htf_cache.get(pair, (None,))[0]
        h1 = _1h_cache.get(pair, (None,))[0]

        sc = _score_cache.get(pair)
        if sc:
            s_val, s_dir = sc
            if s_val >= cfg.aggr_min_score_aligned:
                score_text = Text(f"{s_val} {s_dir}", style="green bold")
            elif s_val >= 40:
                score_text = Text(f"{s_val} {s_dir}", style="yellow")
            else:
                score_text = Text(f"{s_val}", style="dim")
        else:
            score_text = Text("-", style="dim")

        pair_table.add_row(pair, status, _trend_text(m5), _trend_text(htf), _trend_text(h1), score_text, f"${price:.2f}" if price else "-")

    # Direction summary
    buy_count = sum(1 for p in positions.values() if p.side == "Buy")
    sell_count = sum(1 for p in positions.values() if p.side == "Sell")

    console.print(pair_table)
    console.print()

    console.print(
        f"[dim]Scan every {cfg.aggr_scan_interval}s | "
        f"Monitor every {cfg.aggr_monitor_interval}s | "
        f"Score >= {cfg.aggr_min_score_aligned}/{cfg.aggr_min_score_adverse} | "
        f"Dir: {buy_count}B/{sell_count}S (max {cfg.aggr_max_same_direction_buy}B/{cfg.aggr_max_same_direction_sell}S) | "
        f"Leverage {cfg.aggr_leverage}x | "
        f"Max {cfg.aggr_max_positions} pos | "
        f"R:R 1:{cfg.aggr_tp_atr_mult/cfg.aggr_sl_atr_mult:.0f} | "
        f"1H filter {'ON' if cfg.aggr_1h_trend_enabled else 'OFF'} | "
        f"Impulse {'ON' if cfg.aggr_impulse_enabled else 'OFF'}[/dim]"
    )
