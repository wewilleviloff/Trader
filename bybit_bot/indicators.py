from __future__ import annotations

import numpy as np
import pandas as pd
import pandas_ta as ta

from bybit_bot.config import cfg


def calc_ema(df: pd.DataFrame, period: int, col: str = "close") -> pd.Series:
    return ta.ema(df[col], length=period)


def calc_rsi(df: pd.DataFrame, period: int = cfg.rsi_period) -> pd.Series:
    return ta.rsi(df["close"], length=period)


def calc_macd(
    df: pd.DataFrame,
    fast: int | None = None,
    slow: int | None = None,
    signal: int | None = None,
) -> pd.DataFrame:
    f = fast if fast is not None else getattr(cfg, "macd_fast", 8)
    s = slow if slow is not None else getattr(cfg, "macd_slow", 17)
    sig = signal if signal is not None else getattr(cfg, "macd_signal", 9)
    return ta.macd(df["close"], fast=f, slow=s, signal=sig)


def calc_atr(df: pd.DataFrame, period: int = cfg.atr_period) -> pd.Series:
    return ta.atr(df["high"], df["low"], df["close"], length=period)


def calc_volume_sma(df: pd.DataFrame, period: int = cfg.volume_sma_period) -> pd.Series:
    return ta.sma(df["volume"], length=period)


def calc_adx(df: pd.DataFrame, period: int = cfg.adx_period) -> pd.Series:
    adx_df = ta.adx(df["high"], df["low"], df["close"], length=period)
    if adx_df is None:
        return pd.Series(dtype=float)
    col = f"ADX_{period}"
    return adx_df[col] if col in adx_df.columns else adx_df.iloc[:, 0]


def calc_bbands(
    df: pd.DataFrame,
    period: int = 20,
    std_dev: float = 2.0,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Return (lower, mid, upper) Bollinger Bands."""
    bb = ta.bbands(df["close"], length=period, std=std_dev)
    if bb is None:
        empty = pd.Series(dtype=float)
        return empty, empty, empty
    lower = bb.iloc[:, 0]
    mid = bb.iloc[:, 1]
    upper = bb.iloc[:, 2]
    return lower, mid, upper


def calc_vwap(df: pd.DataFrame) -> pd.Series:
    """Cumulative VWAP: typical_price * volume / cumsum(volume).
    typical_price = (high + low + close) / 3
    """
    typical = (df["high"] + df["low"] + df["close"]) / 3
    cum_tp_vol = (typical * df["volume"]).cumsum()
    cum_vol = df["volume"].cumsum()
    vwap = cum_tp_vol / cum_vol.where(cum_vol > 0, float("nan"))
    return vwap


def add_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    df[f"ema_{cfg.ema_fast}"] = calc_ema(df, cfg.ema_fast)
    df[f"ema_{cfg.ema_slow}"] = calc_ema(df, cfg.ema_slow)
    df[f"ema_{cfg.ema_trend_fast}"] = calc_ema(df, cfg.ema_trend_fast)
    df[f"ema_{cfg.ema_trend_slow}"] = calc_ema(df, cfg.ema_trend_slow)

    df["rsi"] = calc_rsi(df)

    macd_df = calc_macd(df)  # uses cfg.macd_fast/slow/signal (8/17/9 for 5m)
    if macd_df is not None:
        df["macd"] = macd_df.iloc[:, 0]
        df["macd_signal"] = macd_df.iloc[:, 1]
        df["macd_hist"] = macd_df.iloc[:, 2]

    df["atr"] = calc_atr(df)
    df["vol_sma"] = calc_volume_sma(df)
    df["adx"] = calc_adx(df)

    bb_lower, bb_mid, bb_upper = calc_bbands(df)
    if len(bb_lower) > 0:
        df["bb_lower"] = bb_lower
        df["bb_mid"] = bb_mid
        df["bb_upper"] = bb_upper

    df["vwap"] = calc_vwap(df)

    return df


# ---------------------------------------------------------------------------
# Candle structure helpers (for entry scoring)
# ---------------------------------------------------------------------------

def is_bullish_engulfing(df: pd.DataFrame, i: int) -> bool:
    """Candle i (green) fully engulfs body of candle i-1 (red)."""
    if i < 1 or i >= len(df):
        return False
    o_curr, c_curr = df["open"].iloc[i], df["close"].iloc[i]
    o_prev, c_prev = df["open"].iloc[i - 1], df["close"].iloc[i - 1]
    if c_curr <= o_curr or c_prev >= o_prev:  # curr must be green, prev red
        return False
    return o_curr <= c_prev and c_curr >= o_prev


def is_bearish_engulfing(df: pd.DataFrame, i: int) -> bool:
    """Candle i (red) fully engulfs body of candle i-1 (green)."""
    if i < 1 or i >= len(df):
        return False
    o_curr, c_curr = df["open"].iloc[i], df["close"].iloc[i]
    o_prev, c_prev = df["open"].iloc[i - 1], df["close"].iloc[i - 1]
    if c_curr >= o_curr or c_prev <= o_prev:  # curr must be red, prev green
        return False
    return o_curr >= c_prev and c_curr <= o_prev


def is_pin_bar_bullish(df: pd.DataFrame, i: int, body_ratio: float = 0.5) -> bool:
    """Long lower wick, small body — rejection of lows."""
    if i < 0 or i >= len(df):
        return False
    o, h, l, c = df["open"].iloc[i], df["high"].iloc[i], df["low"].iloc[i], df["close"].iloc[i]
    body = abs(c - o)
    range_hl = h - l
    if range_hl <= 0:
        return False
    lower_wick = min(o, c) - l
    return lower_wick >= body_ratio * range_hl and body < range_hl * 0.4


def is_pin_bar_bearish(df: pd.DataFrame, i: int, body_ratio: float = 0.5) -> bool:
    """Long upper wick, small body — rejection of highs."""
    if i < 0 or i >= len(df):
        return False
    o, h, l, c = df["open"].iloc[i], df["high"].iloc[i], df["low"].iloc[i], df["close"].iloc[i]
    body = abs(c - o)
    range_hl = h - l
    if range_hl <= 0:
        return False
    upper_wick = h - max(o, c)
    return upper_wick >= body_ratio * range_hl and body < range_hl * 0.4


def close_in_upper_third(df: pd.DataFrame, i: int) -> bool:
    """Close in upper third of candle range (high-low)."""
    if i < 0 or i >= len(df):
        return False
    h, l, c = df["high"].iloc[i], df["low"].iloc[i], df["close"].iloc[i]
    r = h - l
    if r <= 0:
        return False
    return c >= l + r * 2 / 3


def close_in_lower_third(df: pd.DataFrame, i: int) -> bool:
    """Close in lower third of candle range (high-low)."""
    if i < 0 or i >= len(df):
        return False
    h, l, c = df["high"].iloc[i], df["low"].iloc[i], df["close"].iloc[i]
    r = h - l
    if r <= 0:
        return False
    return c <= l + r / 3


# ---------------------------------------------------------------------------
# Market regime detection (chop filter)
# ---------------------------------------------------------------------------

def detect_chop(df: pd.DataFrame, atr_fast: int = 5, atr_slow: int = 20, bb_period: int = 20) -> bool:
    """Return True if market is choppy/ranging — should avoid trading.
    Uses ATR compression (fast ATR / slow ATR) and BB squeeze (bandwidth).
    """
    if len(df) < max(atr_slow, bb_period) + 5:
        return False

    atr_f = ta.atr(df["high"], df["low"], df["close"], length=atr_fast)
    atr_s = ta.atr(df["high"], df["low"], df["close"], length=atr_slow)
    if atr_f is None or atr_s is None:
        return False

    atr_ratio = atr_f.iloc[-1] / atr_s.iloc[-1] if atr_s.iloc[-1] > 0 else 1.0
    if atr_ratio != atr_ratio:
        return False

    bb = ta.bbands(df["close"], length=bb_period, std=2.0)
    if bb is None:
        return False
    bb_upper = bb.iloc[-1, 2]
    bb_lower = bb.iloc[-1, 0]
    bb_mid = bb.iloc[-1, 1]
    if bb_mid <= 0:
        return False
    bb_width = (bb_upper - bb_lower) / bb_mid * 100

    return atr_ratio < 0.7 or bb_width < 0.3


# ---------------------------------------------------------------------------
# Crossover / crossunder detection
# ---------------------------------------------------------------------------

def detect_crossover(series_fast: pd.Series, series_slow: pd.Series, lookback: int = 3) -> bool:
    """Check if fast crossed above slow within the last `lookback` candles."""
    n = min(lookback + 1, len(series_fast), len(series_slow))
    if n < 2:
        return False
    for i in range(1, n):
        prev_f = series_fast.iloc[-(i + 1)]
        prev_s = series_slow.iloc[-(i + 1)]
        curr_f = series_fast.iloc[-i]
        curr_s = series_slow.iloc[-i]
        if prev_f <= prev_s and curr_f > curr_s:
            if series_fast.iloc[-1] > series_slow.iloc[-1]:
                return True
    return False


def detect_crossunder(series_fast: pd.Series, series_slow: pd.Series, lookback: int = 3) -> bool:
    """Check if fast crossed below slow within the last `lookback` candles."""
    n = min(lookback + 1, len(series_fast), len(series_slow))
    if n < 2:
        return False
    for i in range(1, n):
        prev_f = series_fast.iloc[-(i + 1)]
        prev_s = series_slow.iloc[-(i + 1)]
        curr_f = series_fast.iloc[-i]
        curr_s = series_slow.iloc[-i]
        if prev_f >= prev_s and curr_f < curr_s:
            if series_fast.iloc[-1] < series_slow.iloc[-1]:
                return True
    return False


# ---------------------------------------------------------------------------
# RSI Divergence detection
# ---------------------------------------------------------------------------

def _find_local_extrema(series: pd.Series, order: int = 5) -> tuple[list[int], list[int]]:
    """Return indices of local minima and maxima."""
    vals = series.values
    n = len(vals)
    mins, maxs = [], []
    for i in range(order, n - order):
        if np.isnan(vals[i]):
            continue
        lo = all(vals[i] <= vals[i - j] for j in range(1, order + 1) if not np.isnan(vals[i - j]))
        lo = lo and all(vals[i] <= vals[i + j] for j in range(1, order + 1) if not np.isnan(vals[i + j]))
        if lo:
            mins.append(i)
        hi = all(vals[i] >= vals[i - j] for j in range(1, order + 1) if not np.isnan(vals[i - j]))
        hi = hi and all(vals[i] >= vals[i + j] for j in range(1, order + 1) if not np.isnan(vals[i + j]))
        if hi:
            maxs.append(i)
    return mins, maxs


def detect_divergence(
    price: pd.Series,
    rsi: pd.Series,
    lookback: int = 20,
) -> str | None:
    """Detect RSI divergence. Returns 'bullish', 'bearish', or None."""
    if len(price) < lookback or len(rsi) < lookback:
        return None

    p = price.iloc[-lookback:]
    r = rsi.iloc[-lookback:]

    order = max(2, lookback // 8)
    mins_idx, maxs_idx = _find_local_extrema(p, order=order)

    # Bullish: price lower low, RSI higher low
    if len(mins_idx) >= 2:
        i1, i2 = mins_idx[-2], mins_idx[-1]
        if p.iloc[i2] < p.iloc[i1] and r.iloc[i2] > r.iloc[i1]:
            return "bullish"

    # Bearish: price higher high, RSI lower high
    if len(maxs_idx) >= 2:
        i1, i2 = maxs_idx[-2], maxs_idx[-1]
        if p.iloc[i2] > p.iloc[i1] and r.iloc[i2] < r.iloc[i1]:
            return "bearish"

    return None


# ---------------------------------------------------------------------------
# Support / Resistance levels
# ---------------------------------------------------------------------------

def find_sr_levels(
    df: pd.DataFrame,
    window: int = 10,
    num_levels: int = 4,
    cluster_pct: float = 0.005,
) -> list[float]:
    """Find key S/R levels from local highs/lows, clustered by proximity."""
    if len(df) < window * 2 + 1:
        return []

    highs = df["high"].values
    lows = df["low"].values
    levels: list[float] = []

    for i in range(window, len(df) - window):
        if highs[i] == max(highs[i - window:i + window + 1]):
            levels.append(float(highs[i]))
        if lows[i] == min(lows[i - window:i + window + 1]):
            levels.append(float(lows[i]))

    if not levels:
        return []

    levels.sort()
    clustered: list[float] = []
    cluster: list[float] = [levels[0]]

    for lvl in levels[1:]:
        if (lvl - cluster[0]) / cluster[0] < cluster_pct:
            cluster.append(lvl)
        else:
            clustered.append(sum(cluster) / len(cluster))
            cluster = [lvl]
    clustered.append(sum(cluster) / len(cluster))

    current_price = float(df["close"].iloc[-1])
    clustered.sort(key=lambda x: abs(x - current_price))

    return [round(x, 6) for x in clustered[:num_levels]]
