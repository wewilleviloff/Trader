"""Pure signal and filter logic for backtesting. Works with pre-fetched DataFrames."""
from __future__ import annotations

import datetime as _dt
from typing import TYPE_CHECKING

import pandas as pd

from bybit_bot.config import cfg
from bybit_bot.indicators import (
    add_all_indicators,
    calc_ema,
    detect_chop,
    find_sr_levels,
    is_bearish_engulfing,
    is_bullish_engulfing,
    is_pin_bar_bearish,
    is_pin_bar_bullish,
    close_in_lower_third,
    close_in_upper_third,
)

if TYPE_CHECKING:
    pass


def get_trend_from_df(df: pd.DataFrame, ema_fast: int, ema_slow: int) -> str | None:
    """Return 'up', 'down', or None from EMA alignment on last candle."""
    if df.empty or len(df) < ema_slow:
        return None
    ema_f = calc_ema(df, ema_fast)
    ema_s = calc_ema(df, ema_slow)
    if ema_f.iloc[-1] > ema_s.iloc[-1]:
        return "up"
    if ema_f.iloc[-1] < ema_s.iloc[-1]:
        return "down"
    return None


def check_impulse_from_df(df_1h: pd.DataFrame, direction: str) -> str | None:
    """Check 1H RSI OB/OS. Returns block reason or None."""
    if not cfg.aggr_impulse_enabled or df_1h.empty or len(df_1h) < 2:
        return None
    try:
        import pandas_ta as pta
        rsi_s = pta.rsi(df_1h["close"], length=14)
        if rsi_s is None or len(rsi_s) == 0:
            return None
        rv = rsi_s.iloc[-2]
        if rv != rv:
            return None
        rsi_1h = float(rv)
        if direction == "long" and rsi_1h >= cfg.aggr_impulse_1h_rsi_ob:
            return f"impulse_rsi(1H RSI {rsi_1h:.1f}>=70)"
        if direction == "short" and rsi_1h <= cfg.aggr_impulse_1h_rsi_os:
            return f"impulse_rsi(1H RSI {rsi_1h:.1f}<=30)"
        if direction == "short" and rsi_1h > cfg.aggr_impulse_short_rsi_max:
            return f"impulse_rsi(1H RSI {rsi_1h:.1f}>{cfg.aggr_impulse_short_rsi_max})"
    except Exception:
        pass
    return None


def check_atr_exhaustion_from_df(df: pd.DataFrame, idx: int) -> bool:
    """Return True if recent candle range > aggr_atr_exhaustion_mult x ATR."""
    if not cfg.aggr_atr_exhaustion_enabled or "atr" not in df.columns:
        return False
    atr = df["atr"].iloc[idx] if idx < len(df) else 0
    if atr <= 0:
        return False
    lookback = min(cfg.aggr_atr_exhaustion_lookback, idx)
    for i in range(lookback):
        j = idx - 1 - i
        if j < 0:
            break
        rng = df["high"].iloc[j] - df["low"].iloc[j]
        if rng > atr * cfg.aggr_atr_exhaustion_mult:
            return True
    return False


def _check_session_at_time(entry_time: float) -> bool:
    """Return True if entry_time is in session block window."""
    if not cfg.aggr_session_filter_enabled:
        return False
    utc = _dt.datetime.fromtimestamp(entry_time, _dt.timezone.utc)
    utc_total_min = utc.hour * 60 + utc.minute
    for bh1, bm1, bh2, bm2 in cfg.aggr_session_block_windows:
        block_start = bh1 * 60 + bm1
        block_end = bh2 * 60 + bm2
        if block_start <= block_end:
            if block_start <= utc_total_min < block_end:
                return True
        else:
            if utc_total_min >= block_start or utc_total_min < block_end:
                return True
    return False


def _session_state_at_time(entry_time: float) -> str | None:
    """Return 'block', 'quiet', 'boost', or None."""
    if not cfg.aggr_session_filter_enabled:
        return None
    utc = _dt.datetime.fromtimestamp(entry_time, _dt.timezone.utc)
    utc_hour = utc.hour
    for bh1, bm1, bh2, bm2 in cfg.aggr_session_block_windows:
        block_start = bh1 * 60 + bm1
        block_end = bh2 * 60 + bm2
        if block_start <= block_end:
            if block_start <= utc_hour * 60 + utc.minute < block_end:
                return "block"
        else:
            if utc_hour * 60 + utc.minute >= block_start or utc_hour * 60 + utc.minute < block_end:
                return "block"
    if any(start <= utc_hour < end for start, end in cfg.aggr_session_quiet_hours):
        return "quiet"
    if any(start <= utc_hour < end for start, end in cfg.aggr_session_kill_zones):
        return "boost"
    return None


def compute_signal(
    df_1m: pd.DataFrame,
    df_5m: pd.DataFrame,
    df_15m: pd.DataFrame,
    df_1h: pd.DataFrame,
    symbol: str,
    entry_time: float,
) -> dict | None:
    """Compute signal from pre-fetched data. Returns dict(side, entry_price, sl_price, tp_price, score, atr, ...) or None."""
    entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
    df = df_5m if entry_tf == "5" else df_1m
    df = add_all_indicators(df)

    chop_tf = getattr(cfg, "aggr_chop_tf", None) or "5"
    chop_skip = getattr(cfg, "aggr_chop_skip_symbols", None) or []
    df_for_chop = df_5m if chop_tf == "5" else df_1m
    df_for_chop = add_all_indicators(df_for_chop)
    if cfg.aggr_chop_filter_enabled and symbol not in chop_skip and detect_chop(df_for_chop):
        return None

    ema_fast_col = f"ema_{cfg.ema_fast}"
    ema_slow_col = f"ema_{cfg.ema_slow}"
    for col in [ema_fast_col, ema_slow_col, "rsi", "vol_sma"]:
        if col not in df.columns:
            return None

    if len(df) < cfg.ema_slow + 3 or len(df) < 2:
        return None

    idx = len(df) - 2
    ema_f = df[ema_fast_col]
    ema_s = df[ema_slow_col]
    close = df["close"].iloc[idx]
    rsi = float(df["rsi"].iloc[idx])
    vol = df["volume"].iloc[idx]
    vol_sma = df["vol_sma"].iloc[idx]

    if rsi != rsi or vol_sma != vol_sma:
        return None

    ema_aligned_long = ema_f.iloc[idx] > ema_s.iloc[idx]
    ema_aligned_short = ema_f.iloc[idx] < ema_s.iloc[idx]

    direction = None
    rsi_block_active = True
    if ema_aligned_long:
        in_block = rsi_block_active and (cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high)
        rsi_ok = not in_block and cfg.aggr_rsi_long_min <= rsi < cfg.aggr_rsi_long_max
        if rsi_ok:
            direction = "long"
    if direction is None and ema_aligned_short:
        in_block = rsi_block_active and (cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high)
        rsi_ok = not in_block and cfg.aggr_rsi_short_min <= rsi <= cfg.aggr_rsi_short_max
        if rsi_ok:
            direction = "short"

    if direction is None:
        return None

    ema_dist_pct = abs(close - ema_f.iloc[idx]) / close * 100
    if ema_dist_pct > cfg.aggr_max_ema_distance_pct:
        return None

    ema_5m_f = cfg.ema_fast if entry_tf == "5" else cfg.aggr_5m_ema_fast
    ema_5m_s = cfg.ema_slow if entry_tf == "5" else cfg.aggr_5m_ema_slow
    trend_5m = get_trend_from_df(df_5m, ema_5m_f, ema_5m_s) if cfg.aggr_5m_trend_enabled else None
    htf_trend = get_trend_from_df(df_15m, cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
    trend_1h = get_trend_from_df(df_1h, cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow) if cfg.aggr_1h_trend_enabled else None

    score = 20
    n = min(cfg.aggr_momentum_candles + 1, idx + 1)
    if n >= 2:
        if direction == "long":
            mom_count = sum(1 for i in range(n) if idx - i >= 0 and df["close"].iloc[idx - i] > df["open"].iloc[idx - i])
        else:
            mom_count = sum(1 for i in range(n) if idx - i >= 0 and df["close"].iloc[idx - i] < df["open"].iloc[idx - i])
        if mom_count >= 2:
            score += 15

    if (direction == "long" and trend_5m == "up") or (direction == "short" and trend_5m == "down"):
        score += 15
    elif (direction == "long" and trend_5m == "down") or (direction == "short" and trend_5m == "up"):
        score -= 15

    if (direction == "long" and htf_trend == "up") or (direction == "short" and htf_trend == "down"):
        score += 20
    elif (direction == "long" and htf_trend == "down") or (direction == "short" and htf_trend == "up"):
        score -= 20

    macd_hist = df.get("macd_hist")
    if macd_hist is not None and len(macd_hist) > 0:
        mh = macd_hist.iloc[idx]
        if mh == mh and ((direction == "long" and mh > 0) or (direction == "short" and mh < 0)):
            score += 15

    adx_val = df.get("adx")
    if adx_val is not None and len(adx_val) > 0:
        adx = adx_val.iloc[idx]
        if adx == adx and adx >= cfg.aggr_adx_min:
            score += 10

    vol_ratio = vol / vol_sma if vol_sma > 0 else 0
    if vol_ratio >= cfg.aggr_volume_ratio_min:
        score += 10
        if vol_ratio >= 1.5:
            score += 5
    if vol_ratio >= cfg.aggr_whale_vol_boost_mult and cfg.aggr_whale_enabled:
        score += cfg.aggr_whale_vol_boost_score

    sr_levels = find_sr_levels(df)
    near_sr = any(abs(close - lvl) / close * 100 < cfg.aggr_sr_proximity_pct for lvl in (sr_levels or []))
    if not near_sr:
        score += 10

    bb_mid = df.get("bb_mid")
    if bb_mid is not None and len(bb_mid) > 0:
        bbm = bb_mid.iloc[idx]
        if bbm == bbm:
            if (direction == "long" and close > bbm) or (direction == "short" and close < bbm):
                score += 10
            else:
                score += 5

    ema_prox = abs(close - ema_f.iloc[idx]) / close * 100 < cfg.aggr_pullback_proximity_pct
    bb_prox = False
    bb_lower, bb_upper = df.get("bb_lower"), df.get("bb_upper")
    if bb_lower is not None and bb_upper is not None and len(bb_lower) > 0:
        if direction == "long":
            bb_prox = abs(close - bb_lower.iloc[idx]) / close * 100 < cfg.aggr_pullback_proximity_pct
        else:
            bb_prox = abs(close - bb_upper.iloc[idx]) / close * 100 < cfg.aggr_pullback_proximity_pct
    if ema_prox or bb_prox:
        score += 10

    vwap_col = df.get("vwap")
    if vwap_col is not None and len(vwap_col) > 0:
        vwap = vwap_col.iloc[idx]
        if vwap == vwap and vwap > 0 and abs(close - vwap) / close * 100 < cfg.aggr_vwap_proximity_pct:
            score += 10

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
    score += candle_bonus

    if (direction == "long" and trend_1h == "up") or (direction == "short" and trend_1h == "down"):
        score += 15
    elif (direction == "long" and trend_1h == "down") or (direction == "short" and trend_1h == "up"):
        score -= 20

    sess = _session_state_at_time(entry_time)
    if sess == "boost":
        score = max(50, score - cfg.aggr_session_kill_zone_score_bonus)
    elif sess == "quiet":
        score += cfg.aggr_session_quiet_score_penalty

    adverse = (direction == "long" and (trend_5m == "down" or htf_trend == "down")) or \
              (direction == "short" and (trend_5m == "up" or htf_trend == "up"))
    effective_min = cfg.aggr_min_score_adverse if adverse else cfg.aggr_min_score_aligned
    per_sym = cfg.aggr_min_score_per_symbol.get(symbol, {})
    side_key = "Buy" if direction == "long" else "Sell"
    per_sym_min = per_sym.get(side_key) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min

    atr_val = df["atr"].iloc[idx] if "atr" in df.columns else 0
    if atr_val != atr_val:
        atr_val = 0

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
        sl_price = close - sl_dist
        tp_price = close + tp_dist
    else:
        sl_price = close + sl_dist
        tp_price = close - tp_dist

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

    side = "Buy" if direction == "long" else "Sell"
    return {
        "side": side,
        "entry_price": close,
        "sl_price": sl_price,
        "tp_price": tp_price,
        "sl_pct": abs(sl_price - close) / close * 100,
        "tp_pct": abs(tp_price - close) / close * 100,
        "rsi": rsi,
        "score": score,
        "atr": atr_val,
    }


def apply_filters(
    signal: dict,
    df_1m: pd.DataFrame,
    _df_5m: pd.DataFrame,
    _df_15m: pd.DataFrame,
    _df_1h: pd.DataFrame,
    symbol: str,
    entry_time: float,
) -> tuple[bool, str]:
    """Apply all entry filters. Returns (True, 'pass') or (False, reason)."""
    if cfg.aggr_session_filter_enabled and _check_session_at_time(entry_time):
        return False, "session_block"

    direction = "long" if signal["side"] == "Buy" else "short"
    entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
    df_entry = _df_5m if entry_tf == "5" else df_1m
    if "vol_sma" not in df_entry.columns:
        df_entry = add_all_indicators(df_entry)
    idx = len(df_entry) - 2
    if idx < 0:
        return False, "no_candle"

    chop_skip = getattr(cfg, "aggr_chop_skip_symbols", None) or []
    if cfg.aggr_chop_filter_enabled and symbol not in chop_skip:
        chop_tf = getattr(cfg, "aggr_chop_tf", None) or "5"
        df_chop = _df_5m if chop_tf == "5" else df_1m
        df_chop = add_all_indicators(df_chop)
        if len(df_chop) >= 25 and detect_chop(df_chop):
            return False, "chop_block"

    o, c, h, l = df_entry["open"].iloc[idx], df_entry["close"].iloc[idx], df_entry["high"].iloc[idx], df_entry["low"].iloc[idx]
    body = abs(c - o)
    rng = h - l
    if rng > 0:
        body_ratio = body / rng
        if direction == "long" and c > o and body_ratio >= cfg.aggr_strong_candle_body_ratio:
            return False, "strong_candle_block"
        if direction == "short" and c < o and body_ratio >= cfg.aggr_strong_candle_body_ratio:
            return False, "strong_candle_block"

    surge_n = min(cfg.aggr_momentum_surge_candles, idx)
    if surge_n >= 2:
        price_start = df_entry["close"].iloc[idx - surge_n]
        if price_start > 0:
            move_pct = (c - price_start) / price_start * 100
            if direction == "short" and move_pct > cfg.aggr_momentum_surge_pct:
                return False, "surge_block"
            if direction == "long" and move_pct < -cfg.aggr_momentum_surge_pct:
                return False, "surge_block"

    if check_atr_exhaustion_from_df(df_entry, idx):
        return False, "atr_exhaustion_block"

    if cfg.aggr_whale_enabled and "vol_sma" in df_entry.columns:
        vol = df_entry["volume"].iloc[idx]
        vol_sma = df_entry["vol_sma"].iloc[idx]
        if vol_sma > 0 and vol / vol_sma >= cfg.aggr_whale_vol_block_mult:
            return False, "whale_block"

    ema_5m_f = cfg.ema_fast if entry_tf == "5" else cfg.aggr_5m_ema_fast
    ema_5m_s = cfg.ema_slow if entry_tf == "5" else cfg.aggr_5m_ema_slow
    trend_5m = get_trend_from_df(_df_5m, ema_5m_f, ema_5m_s)
    trend_15m = get_trend_from_df(_df_15m, cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
    require_both = getattr(cfg, "aggr_require_both_trends", True)
    if require_both:
        if direction == "long" and (trend_5m != "up" or trend_15m != "up"):
            return False, "gate_block"
        if direction == "short" and (trend_5m != "down" or trend_15m != "down"):
            return False, "gate_block"
    else:
        if direction == "long" and trend_5m != "up" and trend_15m != "up":
            return False, "gate_block"
        if direction == "short" and trend_5m != "down" and trend_15m != "down":
            return False, "gate_block"

    if cfg.aggr_impulse_enabled:
        imp = check_impulse_from_df(_df_1h, direction)
        if imp:
            return False, imp

    trend_1h = get_trend_from_df(_df_1h, cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
    if cfg.aggr_1h_block_enabled and symbol in cfg.aggr_1h_block_symbols and trend_1h:
        if (direction == "long" and trend_1h == "down") or (direction == "short" and trend_1h == "up"):
            return False, "1h_block"

    adverse = (direction == "long" and (trend_5m == "down" or trend_15m == "down")) or \
              (direction == "short" and (trend_5m == "up" or trend_15m == "up"))
    effective_min = cfg.aggr_min_score_adverse if adverse else cfg.aggr_min_score_aligned
    per_sym = cfg.aggr_min_score_per_symbol.get(symbol, {})
    side_key = "Buy" if direction == "long" else "Sell"
    per_sym_min = per_sym.get(side_key) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min
    if signal["score"] < effective_min:
        return False, f"score_block({signal['score']}<{effective_min})"

    return True, "pass"
