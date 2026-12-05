from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from bybit_bot.config import cfg
from bybit_bot.indicators import (
    add_all_indicators,
    calc_vwap,
    detect_crossover,
    detect_crossunder,
    detect_divergence,
    find_sr_levels,
)
from bybit_bot.logger import get_logger
from bybit_bot.market_data import (
    get_klines,
    get_oi_change_pct,
    get_orderbook_imbalance,
    get_spread_pct,
)

log = get_logger(__name__)


class Side(str, Enum):
    BUY = "Buy"
    SELL = "Sell"


@dataclass
class Signal:
    symbol: str
    side: Side
    entry_price: float
    sl_price: float
    tp_price: float
    atr: float
    strength: float         # 0..1 composite confidence
    rsi_at_entry: float = 0.0
    trend_direction: str = ""


def _check_trend_15m(df_15m, symbol: str = "") -> tuple[Optional[str], float]:
    """Primary trend detection on 15M. Returns (direction, strength_bonus)."""
    if df_15m.empty or len(df_15m) < cfg.ema_slow + 1:
        return None, 0.0

    ema_fast_col = f"ema_{cfg.ema_fast}"
    ema_slow_col = f"ema_{cfg.ema_slow}"

    for col in [ema_fast_col, ema_slow_col, "rsi"]:
        if col not in df_15m.columns:
            return None, 0.0

    ema_f = df_15m[ema_fast_col].iloc[-1]
    ema_s = df_15m[ema_slow_col].iloc[-1]
    close = df_15m["close"].iloc[-1]
    rsi = df_15m["rsi"].iloc[-1]
    hist = df_15m["macd_hist"].iloc[-1] if "macd_hist" in df_15m.columns else 0

    if ema_f != ema_f or ema_s != ema_s or rsi != rsi:
        return None, 0.0

    adx_val = df_15m["adx"].iloc[-1] if "adx" in df_15m.columns else float("nan")
    if adx_val == adx_val and adx_val < cfg.adx_min_trend:
        if not cfg.testnet:
            log.debug("REJECTED %s | reason: 15M ADX flat (%.1f < %.1f)", symbol, adx_val, cfg.adx_min_trend)
            return None, 0.0

    direction = None
    strength_bonus = 0.0

    if ema_f > ema_s and close > ema_s:
        direction = "long"
    elif ema_f < ema_s and close < ema_s:
        direction = "short"

    if direction is None:
        log.debug("REJECTED %s | reason: 15M no clear trend (EMA9=%.4f EMA21=%.4f close=%.4f)",
                  symbol, ema_f, ema_s, close)
        return None, 0.0

    if direction == "long" and rsi > cfg.rsi_trend_overbought:
        log.debug("REJECTED %s | reason: 15M RSI overbought %.1f", symbol, rsi)
        return None, 0.0
    if direction == "short" and rsi < cfg.rsi_trend_oversold:
        log.debug("REJECTED %s | reason: 15M RSI oversold %.1f", symbol, rsi)
        return None, 0.0

    macd_confirms = (direction == "long" and hist > 0) or (direction == "short" and hist < 0)
    if macd_confirms:
        strength_bonus += 0.1

    if cfg.use_divergence and "rsi" in df_15m.columns:
        div = detect_divergence(df_15m["close"], df_15m["rsi"], lookback=cfg.divergence_lookback)
        if div is not None:
            if (div == "bullish" and direction == "long") or (div == "bearish" and direction == "short"):
                strength_bonus += 0.2
                log.debug("15M %s divergence confirms %s (+0.2)", div, direction)
            elif (div == "bullish" and direction == "short") or (div == "bearish" and direction == "long"):
                log.debug("REJECTED %s | reason: 15M %s divergence contradicts %s", symbol, div, direction)
                return None, 0.0

    log.debug("15M trend %s: EMA9=%.4f EMA21=%.4f MACD=%s ADX=%.1f RSI=%.1f",
              direction, ema_f, ema_s, "OK" if macd_confirms else "weak", adx_val if adx_val == adx_val else 0, rsi)
    return direction, strength_bonus


def _check_1h_bias(df_1h, direction: str, symbol: str = "") -> tuple[bool, float]:
    """1H background filter. Returns (pass, strength_adjustment).
    If 1H agrees: +0.1 strength. If contradicts: reject.
    If unclear: pass with 0.
    """
    if df_1h.empty:
        return True, 0.0

    ema_fast_col = f"ema_{cfg.ema_trend_fast}"
    ema_slow_col = f"ema_{cfg.ema_trend_slow}"

    if ema_fast_col not in df_1h.columns or ema_slow_col not in df_1h.columns:
        return True, 0.0

    ema_f = df_1h[ema_fast_col].iloc[-1]
    ema_s = df_1h[ema_slow_col].iloc[-1]

    if ema_f != ema_f or ema_s != ema_s:
        return True, 0.0

    if ema_f > ema_s:
        h1_dir = "long"
    elif ema_f < ema_s:
        h1_dir = "short"
    else:
        return True, 0.0

    if h1_dir == direction:
        log.debug("1H bias confirms %s (+0.1)", direction)
        return True, 0.1

    log.debug("1H bias %s contradicts %s — strength penalty -0.15", h1_dir, direction)
    return True, -0.15


def _check_entry(df_5m, direction: str, symbol: str = "") -> tuple[bool, float]:
    """5M entry: fresh crossover + momentum + RSI + volume. Returns (triggered, strength)."""
    if df_5m.empty or len(df_5m) < cfg.ema_slow + 5:
        return False, 0.0

    ema_fast_col = f"ema_{cfg.ema_fast}"
    ema_slow_col = f"ema_{cfg.ema_slow}"

    for col in [ema_fast_col, ema_slow_col, "rsi", "vol_sma"]:
        if col not in df_5m.columns:
            return False, 0.0

    ema_f = df_5m[ema_fast_col]
    ema_s = df_5m[ema_slow_col]
    rsi = df_5m["rsi"].iloc[-1]
    vol = df_5m["volume"].iloc[-1]
    vol_sma = df_5m["vol_sma"].iloc[-1]

    if rsi != rsi or vol_sma != vol_sma:
        return False, 0.0

    if direction == "long":
        cross = detect_crossover(ema_f, ema_s)
        ema_aligned = ema_f.iloc[-1] > ema_s.iloc[-1]
        rsi_ok = cfg.rsi_long_min <= rsi <= cfg.rsi_long_max
    else:
        cross = detect_crossunder(ema_f, ema_s)
        ema_aligned = ema_f.iloc[-1] < ema_s.iloc[-1]
        rsi_ok = cfg.rsi_short_min <= rsi <= cfg.rsi_short_max

    if cfg.testnet and not rsi_ok:
        log.debug("5M RSI=%.1f out of range but testnet — allowing", rsi)
        rsi_ok = True

    if cfg.testnet:
        vol_ok = True
    elif vol_sma > 0 and vol > 0:
        vol_ok = vol > 0.5 * vol_sma
    else:
        vol_ok = True

    # Fresh crossover: check if crossover happened within last 3 candles
    fresh_cross = False
    if cross:
        fresh_cross = True
    elif ema_aligned:
        for i in range(2, min(5, len(df_5m))):
            prev_f = ema_f.iloc[-i]
            prev_s = ema_s.iloc[-i]
            if prev_f != prev_f or prev_s != prev_s:
                break
            if direction == "long" and prev_f <= prev_s:
                fresh_cross = True
                break
            if direction == "short" and prev_f >= prev_s:
                fresh_cross = True
                break

    # Momentum: last 3 closes should trend in our direction
    momentum_ok = False
    if len(df_5m) >= 4:
        closes = df_5m["close"].iloc[-4:].tolist()
        if direction == "long":
            rising = sum(1 for i in range(1, len(closes)) if closes[i] > closes[i-1])
            momentum_ok = rising >= 2
        else:
            falling = sum(1 for i in range(1, len(closes)) if closes[i] < closes[i-1])
            momentum_ok = falling >= 2

    entry_ok = ema_aligned and (fresh_cross or momentum_ok)

    log.debug(
        "5M check %s: cross=%s fresh=%s ema_aligned=%s momentum=%s rsi=%.1f(ok=%s) vol=%.1f/%.1f(ok=%s)",
        direction, cross, fresh_cross, ema_aligned, momentum_ok, rsi, rsi_ok, vol, vol_sma, vol_ok,
    )

    if not (entry_ok and rsi_ok and vol_ok):
        reasons = []
        if not entry_ok:
            reasons.append(f"no entry (fresh_cross={fresh_cross} momentum={momentum_ok} aligned={ema_aligned})")
        if not rsi_ok:
            reasons.append(f"RSI={rsi:.1f}")
        if not vol_ok:
            reasons.append("low volume")
        log.debug("REJECTED %s | reason: 5M %s", symbol, ", ".join(reasons))
        return False, 0.0

    vol_ratio = vol / vol_sma if vol_sma > 0 else 1.0
    rsi_mid = 55.0 if direction == "long" else 45.0
    rsi_strength = 1.0 - abs(rsi - rsi_mid) / 30.0
    strength = min(1.0, max(0.1, (vol_ratio * 0.5 + rsi_strength * 0.5)))
    return True, strength


def _check_1m_refinement(df_1m, direction: str) -> bool:
    """1m refinement: EMA9/21 aligned with direction, price on correct side of EMA21."""
    if df_1m.empty or len(df_1m) < cfg.ema_slow + 1:
        return False

    ema_fast_col = f"ema_{cfg.ema_fast}"
    ema_slow_col = f"ema_{cfg.ema_slow}"
    if ema_fast_col not in df_1m.columns or ema_slow_col not in df_1m.columns:
        return False

    close = df_1m["close"].iloc[-1]
    ema_f = df_1m[ema_fast_col].iloc[-1]
    ema_s = df_1m[ema_slow_col].iloc[-1]

    if close != close or ema_f != ema_f or ema_s != ema_s:
        return False

    if direction == "long":
        ema_aligned = ema_f > ema_s
        price_ok = close > ema_s
    else:
        ema_aligned = ema_f < ema_s
        price_ok = close < ema_s

    return ema_aligned and price_ok


def _apply_session_filter(strength: float, symbol: str = "") -> bool:
    """Return False if signal should be rejected based on time-of-day."""
    if not cfg.use_session_filter:
        return True
    hour = datetime.now(timezone.utc).hour
    if cfg.quiet_hours_start <= hour < cfg.quiet_hours_end:
        if strength < cfg.quiet_min_strength:
            log.debug("REJECTED %s | reason: quiet hours strength %.2f < %.2f",
                       symbol, strength, cfg.quiet_min_strength)
            return False
        log.debug("Session filter: quiet hours pass | strength %.2f >= %.2f", strength, cfg.quiet_min_strength)
    return True


def _apply_oi_filter(symbol: str, direction: str, strength: float) -> tuple[bool, float]:
    """Apply OI filter. Returns (pass, strength_adjusted)."""
    if not cfg.use_oi_filter:
        return True, strength

    oi_change = get_oi_change_pct(symbol, interval_time=cfg.oi_interval, periods=2)
    if oi_change is None:
        return True, strength

    if oi_change < cfg.oi_change_skip:
        log.debug(
            "REJECTED %s | reason: OI change %.2f%% < %.2f%% (unwinding)",
            symbol, oi_change * 100, cfg.oi_change_skip * 100,
        )
        return False, strength

    if oi_change >= cfg.oi_change_min_rise:
        bonus = min(cfg.oi_change_bonus, 0.1)
        strength = min(1.0, strength + bonus)
        log.debug("%s: OI change +%.2f%% — strength bonus +%.2f", symbol, oi_change * 100, bonus)
    else:
        log.debug("%s: OI filter pass | OI change %.2f%%", symbol, oi_change * 100)

    return True, strength


def _apply_sr_filter(
    direction: str,
    entry_price: float,
    atr: float,
    sr_levels: list[float],
    symbol: str = "",
) -> float | None:
    """Check S/R levels. Returns adjusted TP price or None to reject the trade."""
    if not cfg.use_sr_levels or not sr_levels:
        return None

    min_dist = atr * cfg.sr_min_distance_atr

    if direction == "long":
        resistances = [lvl for lvl in sr_levels if lvl > entry_price]
        if resistances:
            nearest_r = min(resistances)
            if nearest_r - entry_price < min_dist:
                log.debug("REJECTED %s | reason: S/R resistance %.4f too close — skip long", symbol, nearest_r)
                return -1.0
            return nearest_r
    else:
        supports = [lvl for lvl in sr_levels if lvl < entry_price]
        if supports:
            nearest_s = max(supports)
            if entry_price - nearest_s < min_dist:
                log.debug("REJECTED %s | reason: S/R support %.4f too close — skip short", symbol, nearest_s)
                return -1.0
            return nearest_s

    return None


def generate_signal(symbol: str) -> Optional[Signal]:
    try:
        df_1h = get_klines(symbol, interval=cfg.tf_trend, limit=cfg.kline_limit)
        df_15m = get_klines(symbol, interval=cfg.tf_confirm, limit=cfg.kline_limit)
        df_5m = get_klines(symbol, interval=cfg.tf_entry, limit=cfg.kline_limit)
    except Exception as e:
        log.error("Failed to fetch klines for %s: %s", symbol, e)
        return None

    df_1h = add_all_indicators(df_1h)
    df_15m = add_all_indicators(df_15m)
    df_5m = add_all_indicators(df_5m)

    # Step 1: 15M primary trend
    direction, trend_bonus = _check_trend_15m(df_15m, symbol)
    if direction is None:
        return None

    # Step 2: 1H background bias
    h1_ok, h1_bonus = _check_1h_bias(df_1h, direction, symbol)
    if not h1_ok:
        return None

    # Step 3: 5M entry (fresh crossover + momentum)
    triggered, strength = _check_entry(df_5m, direction, symbol)
    if not triggered:
        return None

    strength = min(1.0, strength + trend_bonus + h1_bonus)

    # Step 4: 1m refinement
    if cfg.use_1m_refinement or cfg.use_scalping_filters:
        try:
            df_1m = get_klines(symbol, interval=cfg.tf_scalp, limit=50)
            df_1m = add_all_indicators(df_1m)
            if not _check_1m_refinement(df_1m, direction):
                log.debug("REJECTED %s | reason: 1m refinement failed for %s", symbol, direction)
                return None
        except Exception as e:
            log.debug("REJECTED %s | reason: 1m refinement error: %s", symbol, e)
            return None

    # Min strength filter
    hour = datetime.now(timezone.utc).hour
    if cfg.active_hours_start <= hour < cfg.active_hours_end:
        min_strength_threshold = cfg.active_min_strength
    else:
        min_strength_threshold = cfg.min_strength
    if cfg.is_real_data and strength < min_strength_threshold:
        log.debug("REJECTED %s | reason: strength %.2f < %.2f", symbol, strength, min_strength_threshold)
        return None

    # Session filter
    if not _apply_session_filter(strength, symbol):
        return None

    # OI filter
    oi_ok, strength = _apply_oi_filter(symbol, direction, strength)
    if not oi_ok:
        return None

    entry_price = df_5m["close"].iloc[-1]
    atr = df_5m["atr"].iloc[-1]
    rsi_at_entry = df_5m["rsi"].iloc[-1] if "rsi" in df_5m.columns else 0.0

    if atr != atr or atr <= 0:
        log.warning("%s: invalid ATR, skipping signal", symbol)
        return None

    # Volatility-adjusted SL
    atr_pct = atr / entry_price * 100
    sl_mult = cfg.sl_atr_multiplier_high_vol if atr_pct > cfg.sl_high_vol_atr_pct else cfg.sl_atr_multiplier
    sl_distance = atr * sl_mult
    min_sl_distance = entry_price * (cfg.sl_min_distance_pct / 100)
    if sl_distance < min_sl_distance:
        sl_distance = min_sl_distance
        log.debug("%s: SL widened to min %.2f%%", symbol, cfg.sl_min_distance_pct)

    if direction == "long":
        sl_price = entry_price - sl_distance
        tp_price = entry_price + sl_distance * cfg.tp_rr_ratio
        side = Side.BUY
    else:
        sl_price = entry_price + sl_distance
        tp_price = entry_price - sl_distance * cfg.tp_rr_ratio
        side = Side.SELL

    # S/R filter
    sr_levels = find_sr_levels(df_1h)
    sr_result = _apply_sr_filter(direction, entry_price, atr, sr_levels, symbol)
    if sr_result is not None:
        if sr_result == -1.0:
            return None
        if direction == "long" and sr_result < tp_price:
            log.debug("%s: TP adjusted %.4f -> %.4f (resistance)", symbol, tp_price, sr_result)
            tp_price = sr_result
        elif direction == "short" and sr_result > tp_price:
            log.debug("%s: TP adjusted %.4f -> %.4f (support)", symbol, tp_price, sr_result)
            tp_price = sr_result

    # Scalping filters
    if cfg.use_scalping_filters:
        ob_result = get_orderbook_imbalance(symbol, depth=cfg.orderbook_depth)
        if ob_result is not None:
            _, _, imbalance = ob_result
            if direction == "long" and imbalance < -cfg.orderbook_imbalance_min:
                log.debug("REJECTED %s | reason: orderbook imbalance %.2f for long", symbol, imbalance)
                return None
            if direction == "short" and imbalance > cfg.orderbook_imbalance_min:
                log.debug("REJECTED %s | reason: orderbook imbalance %.2f for short", symbol, imbalance)
                return None

        vwap_series = calc_vwap(df_5m)
        vwap = vwap_series.iloc[-1] if len(vwap_series) > 0 else float("nan")
        if vwap == vwap and vwap > 0:
            deviation_pct = abs(entry_price - vwap) / vwap * 100
            if deviation_pct > cfg.vwap_max_deviation_pct:
                log.debug("REJECTED %s | reason: VWAP deviation %.2f%% > %.2f%%",
                          symbol, deviation_pct, cfg.vwap_max_deviation_pct)
                return None

        spread_pct_val = get_spread_pct(symbol)
        if spread_pct_val is not None and spread_pct_val > cfg.spread_max_pct:
            log.debug("REJECTED %s | reason: spread %.2f%% > %.2f%%",
                      symbol, spread_pct_val, cfg.spread_max_pct)
            return None

    signal = Signal(
        symbol=symbol,
        side=side,
        entry_price=round(entry_price, 6),
        sl_price=round(sl_price, 6),
        tp_price=round(tp_price, 6),
        atr=round(atr, 6),
        strength=round(strength, 3),
        rsi_at_entry=round(rsi_at_entry, 1),
        trend_direction=direction,
    )

    adx_15m = df_15m["adx"].iloc[-1] if "adx" in df_15m.columns else 0
    sl_dist_pct = abs(entry_price - sl_price) / entry_price * 100
    log.info(
        "SIGNAL %s %s @ %.4f | SL %.4f (%.2f%%) | TP %.4f | STR %.2f | ADX15m %.1f | RSI %.1f",
        side.value, symbol, entry_price, sl_price, sl_dist_pct, tp_price, strength,
        adx_15m if adx_15m == adx_15m else 0, rsi_at_entry,
    )
    return signal
