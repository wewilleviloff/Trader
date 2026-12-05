"""Diagnose why entries are blocked for given symbols. Run: python -m scripts.diagnose_entry BTCUSDT XAUTUSDT"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bybit_bot.config import cfg
from bybit_bot.market_data import get_klines
from bybit_bot.indicators import add_all_indicators, detect_chop, calc_ema


def main():
    symbols = sys.argv[1:] if len(sys.argv) > 1 else ["BTCUSDT", "XAUTUSDT"]
    entry_tf = getattr(cfg, "aggr_entry_tf", None) or "5"
    idx = 48  # last closed = len-2 for 50 candles

    for symbol in symbols:
        print(f"\n=== {symbol} ===")
        try:
            df = get_klines(symbol, interval=entry_tf, limit=50)
        except Exception as e:
            print(f"  ERROR: {e}")
            continue
        df = add_all_indicators(df)

        close = df["close"].iloc[idx]
        rsi = float(df["rsi"].iloc[idx])
        ema_f = df[f"ema_{cfg.ema_fast}"].iloc[idx]
        ema_s = df[f"ema_{cfg.ema_slow}"].iloc[idx]
        vol = df["volume"].iloc[idx]
        vol_sma = df["vol_sma"].iloc[idx]
        vol_ratio = vol / vol_sma if vol_sma > 0 else 0

        ema_aligned_long = ema_f > ema_s
        ema_aligned_short = ema_f < ema_s

        # 5m trend from last closed (idx) vs last row
        ema_f_last = df[f"ema_{cfg.ema_fast}"].iloc[-1]
        ema_s_last = df[f"ema_{cfg.ema_slow}"].iloc[-1]
        trend_closed = "up" if ema_f > ema_s else ("down" if ema_f < ema_s else "flat")
        trend_current = "up" if ema_f_last > ema_s_last else ("down" if ema_f_last < ema_s_last else "flat")

        print(f"  Close: {close:.2f} | RSI: {rsi:.1f} | Vol ratio: {vol_ratio:.2f}")
        print(f"  EMA9/21 (closed): {ema_f:.4f} / {ema_s:.4f} -> aligned_long={ema_aligned_long}, short={ema_aligned_short}")
        print(f"  Trend (closed candle): {trend_closed} | Trend (current): {trend_current}")

        # Chop
        chop = detect_chop(df)
        print(f"  CHOP: {chop}")

        # Direction
        direction = None
        if ema_aligned_long:
            in_block = cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high
            rsi_ok = not in_block and cfg.aggr_rsi_long_min <= rsi < cfg.aggr_rsi_long_max
            if rsi_ok:
                direction = "long"
            else:
                print(f"  BUY RSI block: in_block={in_block} (45-65), need 35-65, rsi={rsi:.1f}")
        if direction is None and ema_aligned_short:
            in_block = cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high
            rsi_ok = not in_block and cfg.aggr_rsi_short_min <= rsi <= cfg.aggr_rsi_short_max
            if rsi_ok:
                direction = "short"
            else:
                print(f"  SELL RSI block: in_block={in_block} (45-56), need {cfg.aggr_rsi_short_min}-{cfg.aggr_rsi_short_max}, rsi={rsi:.1f}")

        if direction:
            ema_dist = abs(close - ema_f) / close * 100
            print(f"  Direction: {direction} | EMA dist: {ema_dist:.2f}% (max {cfg.aggr_max_ema_distance_pct}%)")
            if ema_dist > cfg.aggr_max_ema_distance_pct:
                print(f"  ANTI-CHASE block: dist {ema_dist:.2f}% > {cfg.aggr_max_ema_distance_pct}%")
        else:
            print(f"  Direction: None (EMA or RSI gate failed)")


if __name__ == "__main__":
    main()
