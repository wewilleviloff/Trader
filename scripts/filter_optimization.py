"""Filter combination optimizer: find best filter set for WR and PnL on past trades."""
from __future__ import annotations

import itertools
import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from bybit_bot.config import cfg
from bybit_bot.indicators import calc_ema, detect_chop

DB_PATH = Path(__file__).resolve().parent.parent / "logs" / "trades.db"
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "klines"

# pnl_usd in DB comes from Bybit closedPnl — already NET (includes open/close fees).
# Do NOT subtract fees again.

FILTER_IDS = [
    "session",
    "chop",
    "strong_candle",
    "surge",
    "atr_exhaustion",
    "whale",
    "gate",
    "impulse",
    "1h_block",
    "score",
    "rsi",
]


@dataclass
class TradeWithFilters:
    """Trade with per-filter blocked flags."""
    id: int
    symbol: str
    side: str
    pnl_usd: float
    entry_time: float
    signal_strength: float
    rsi_at_entry: float
    blocked: dict[str, bool] = field(default_factory=dict)


def _get_provider():
    """Lazy import to avoid circular deps."""
    from scripts.backtest_historical import HistoricalKlineProvider
    return HistoricalKlineProvider(data_dir=DATA_DIR)


def _get_trend_from_df(df: pd.DataFrame, ema_fast: int, ema_slow: int) -> str | None:
    if df.empty or len(df) < ema_slow:
        return None
    ema_f = calc_ema(df, ema_fast)
    ema_s = calc_ema(df, ema_slow)
    close = df["close"].iloc[-1]
    ef, es = ema_f.iloc[-1], ema_s.iloc[-1]
    if close > ef and ef > es:
        return "up"
    if close < ef and ef < es:
        return "down"
    return "flat"


def _check_session(entry_time: float) -> bool:
    """Return True if blocked."""
    if not cfg.aggr_session_filter_enabled:
        return False
    import datetime as _dt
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


def _check_rsi(side: str, rsi: float | None) -> bool:
    if rsi is None or rsi <= 0:
        return False
    if side == "Buy":
        if rsi >= cfg.aggr_rsi_long_max:
            return True
        if cfg.aggr_rsi_long_block_low <= rsi < cfg.aggr_rsi_long_block_high:
            return True
    else:
        if cfg.aggr_rsi_short_block_low <= rsi < cfg.aggr_rsi_short_block_high:
            return True
    return False


def _check_score(
    side: str,
    score: float,
    trend_5m: str | None,
    trend_15m: str | None,
    symbol: str,
) -> bool:
    adverse = (side == "Buy" and (trend_5m == "down" or trend_15m == "down")) or \
             (side == "Sell" and (trend_5m == "up" or trend_15m == "up"))
    effective_min = cfg.aggr_min_score_adverse if adverse else cfg.aggr_min_score_aligned
    per_sym = cfg.aggr_min_score_per_symbol.get(symbol, {})
    per_sym_min = per_sym.get(side) or per_sym.get("*")
    if per_sym_min is not None:
        effective_min = per_sym_min
    return score < effective_min


def _check_impulse(df_1h: pd.DataFrame, direction: str) -> bool:
    if not cfg.aggr_impulse_enabled or df_1h.empty or len(df_1h) < 2:
        return False
    try:
        import pandas_ta as pta
        rsi_s = pta.rsi(df_1h["close"], length=14)
        if rsi_s is None or len(rsi_s) == 0:
            return False
        rv = rsi_s.iloc[-2]
        if rv != rv:
            return False
        rsi_1h = float(rv)
        if direction == "long" and rsi_1h >= cfg.aggr_impulse_1h_rsi_ob:
            return True
        if direction == "short" and rsi_1h <= cfg.aggr_impulse_1h_rsi_os:
            return True
    except Exception:
        pass
    return False


def _check_atr_exhaustion(df: pd.DataFrame, idx: int) -> bool:
    if not cfg.aggr_atr_exhaustion_enabled or "atr" not in df.columns:
        return False
    atr_val = df["atr"].iloc[idx] if idx < len(df) else 0
    if atr_val <= 0 or atr_val != atr_val:
        return False
    lookback = min(cfg.aggr_atr_exhaustion_lookback, idx)
    for i in range(lookback):
        j = idx - 1 - i
        if j < 0:
            break
        rng = df["high"].iloc[j] - df["low"].iloc[j]
        if rng > atr_val * cfg.aggr_atr_exhaustion_mult:
            return True
    return False


def _eval_trade_filters(trade: dict, provider) -> TradeWithFilters | None:
    """Evaluate all 11 filters for a trade. Returns None if klines unavailable."""
    symbol = trade["symbol"]
    side = trade["side"]
    entry_time = float(trade["entry_time"])
    entry_ms = int(entry_time * 1000)
    direction = "long" if side == "Buy" else "short"
    score = (trade.get("signal_strength") or 0) * 100
    rsi = trade.get("rsi_at_entry")

    blocked: dict[str, bool] = {}

    # 1. session
    blocked["session"] = _check_session(entry_time)

    # 2. rsi (no klines needed)
    blocked["rsi"] = _check_rsi(side, rsi)

    # Need klines for the rest
    df_1m = provider.get_klines(symbol, "1", entry_ms, 60)
    df_5m = provider.get_klines(symbol, "5", entry_ms, 60)
    df_15m = provider.get_klines(symbol, "15", entry_ms, 60)
    df_1h = provider.get_klines(symbol, "60", entry_ms, 30)

    if df_1m.empty or len(df_1m) < cfg.aggr_momentum_surge_candles + 5:
        return None
    if df_5m.empty or len(df_5m) < cfg.aggr_5m_ema_slow:
        return None
    if df_15m.empty or len(df_15m) < cfg.aggr_htf_ema_slow:
        return None
    if df_1h.empty or len(df_1h) < 2:
        return None

    idx = len(df_1m) - 2
    if idx < cfg.aggr_momentum_surge_candles:
        return None

    # 3. chop
    df_slice = df_1m.loc[: idx + 1]
    blocked["chop"] = (
        cfg.aggr_chop_filter_enabled
        and len(df_slice) >= 25
        and detect_chop(df_slice)
    )

    # 4. strong_candle
    o, c, h, l = (
        df_1m["open"].iloc[idx],
        df_1m["close"].iloc[idx],
        df_1m["high"].iloc[idx],
        df_1m["low"].iloc[idx],
    )
    body = abs(c - o)
    rng = h - l
    strong = False
    if rng > 0:
        body_ratio = body / rng
        if direction == "long" and c > o and body_ratio >= cfg.aggr_strong_candle_body_ratio:
            strong = True
        if direction == "short" and c < o and body_ratio >= cfg.aggr_strong_candle_body_ratio:
            strong = True
    blocked["strong_candle"] = cfg.aggr_strong_candle_filter_enabled and strong

    # 5. surge
    surge_n = min(cfg.aggr_momentum_surge_candles, idx)
    surge = False
    if surge_n >= 2:
        price_start = df_1m["close"].iloc[idx - surge_n]
        price_now = df_1m["close"].iloc[idx]
        if price_start > 0:
            move_pct = (price_now - price_start) / price_start * 100
            if direction == "short" and move_pct > cfg.aggr_momentum_surge_pct:
                surge = True
            if direction == "long" and move_pct < -cfg.aggr_momentum_surge_pct:
                surge = True
    blocked["surge"] = surge

    # 6. atr_exhaustion
    blocked["atr_exhaustion"] = _check_atr_exhaustion(df_1m, idx)

    # 7. whale
    whale = False
    if cfg.aggr_whale_enabled and "vol_sma" in df_1m.columns:
        vol = df_1m["volume"].iloc[idx]
        vol_sma = df_1m["vol_sma"].iloc[idx]
        if vol_sma > 0 and vol / vol_sma >= cfg.aggr_whale_vol_block_mult:
            whale = True
    blocked["whale"] = whale

    # 8. gate
    trend_5m = _get_trend_from_df(df_5m, cfg.aggr_5m_ema_fast, cfg.aggr_5m_ema_slow)
    trend_15m = _get_trend_from_df(df_15m, cfg.aggr_htf_ema_fast, cfg.aggr_htf_ema_slow)
    gate = False
    if trend_5m and trend_15m:
        if side == "Buy" and trend_5m != "up" and trend_15m != "up":
            gate = True
        if side == "Sell" and trend_5m != "down" and trend_15m != "down":
            gate = True
    blocked["gate"] = gate

    # 9. impulse
    blocked["impulse"] = _check_impulse(df_1h, direction)

    # 10. 1h_block
    trend_1h = _get_trend_from_df(df_1h, 9, 21)
    h1_block = False
    if symbol in cfg.aggr_1h_block_symbols and trend_1h:
        if (direction == "long" and trend_1h == "down") or (direction == "short" and trend_1h == "up"):
            h1_block = True
    blocked["1h_block"] = h1_block

    # 11. score (needs trend_5m, trend_15m)
    blocked["score"] = _check_score(side, score, trend_5m, trend_15m, symbol)

    return TradeWithFilters(
        id=trade["id"],
        symbol=symbol,
        side=side,
        pnl_usd=float(trade["pnl_usd"]),
        entry_time=entry_time,
        signal_strength=float(trade.get("signal_strength") or 0),
        rsi_at_entry=float(rsi) if rsi is not None else 0,
        blocked=blocked,
    )


def _stats(trades: list[TradeWithFilters]) -> tuple[int, float, float]:
    """Return (n, wr, pnl). pnl_usd is already net (Bybit closedPnl includes fees)."""
    n = len(trades)
    if n == 0:
        return 0, 0.0, 0.0
    wins = sum(1 for t in trades if t.pnl_usd > 0)
    pnl = sum(t.pnl_usd for t in trades)
    wr = wins / n * 100
    return n, wr, pnl


def run(
    days: int = 7,
    min_trades: int = 10,
    output_path: str | None = None,
) -> None:
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    cutoff = time.time() - days * 86400
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
                  hold_seconds, closed_by, signal_strength, rsi_at_entry,
                  entry_time, exit_time
           FROM trades
           WHERE status='closed' AND trend_direction='aggr'
             AND entry_time >= ?
           ORDER BY entry_time ASC""",
        (cutoff,),
    ).fetchall()
    conn.close()

    trades_raw = [dict(r) for r in rows]
    if not trades_raw:
        print(f"No trades in last {days} days.")
        return

    print(f"Loading {len(trades_raw)} trades (last {days} days)...")
    provider = _get_provider()

    evaluated: list[TradeWithFilters] = []
    skipped = 0
    for i, t in enumerate(trades_raw):
        twf = _eval_trade_filters(t, provider)
        if twf is None:
            skipped += 1
            continue
        evaluated.append(twf)
        if (i + 1) % 50 == 0:
            print(f"  {i+1}/{len(trades_raw)}...")

    if skipped > 0:
        print(f"Skipped {skipped} trades (no parquet data). Run: python -m scripts download-klines --days {days}")
    print(f"Evaluated {len(evaluated)} trades with filter matrix.")

    if len(evaluated) < min_trades:
        print(f"Too few trades ({len(evaluated)} < {min_trades}). Increase --days or lower --min-trades.")
        return

    # Baseline
    n_b, wr_b, pnl_b = _stats(evaluated)
    print()
    print("=" * 60)
    print("BASELINE (all trades)")
    print(f"  N={n_b}  WR={wr_b:.1f}%  PnL=${pnl_b:.2f} (net, fees included)")
    print()
    print("WARNING: 7 days = small sample. Results are indicative.")
    print("=" * 60)

    # Per-filter impact
    print()
    print("PER-FILTER IMPACT (if added to baseline)")
    print("-" * 50)
    for fid in FILTER_IDS:
        passing = [t for t in evaluated if not t.blocked.get(fid, False)]
        n, wr, pnl = _stats(passing)
        blocked_count = n_b - n
        blocked_pnl = sum(t.pnl_usd for t in evaluated if t.blocked.get(fid, False))
        print(f"  {fid:15} blocks {blocked_count:3}  remaining WR={wr:.1f}% PnL=${pnl:.2f}  blocked_pnl=${blocked_pnl:+.2f}")

    # Per-symbol, per-filter: which filters help (block losses) vs hurt (block profits)
    print()
    print("PER-SYMBOL FILTER IMPACT (blocked_pnl < 0 = helps, > 0 = hurts)")
    print("-" * 70)
    symbols = sorted({t.symbol for t in evaluated})
    for sym in symbols:
        sym_trades = [t for t in evaluated if t.symbol == sym]
        sym_total = sum(t.pnl_usd for t in sym_trades)
        helps: list[str] = []
        hurts: list[str] = []
        for fid in FILTER_IDS:
            blocked = [t for t in sym_trades if t.blocked.get(fid, False)]
            if not blocked:
                continue
            bp = sum(t.pnl_usd for t in blocked)
            s = f"{fid}=${bp:+.2f}(n={len(blocked)})"
            if bp < 0:
                helps.append(s)
            else:
                hurts.append(s)
        if helps or hurts:
            print(f"  {sym:14} total=${sym_total:+.2f} n={len(sym_trades)}")
            if helps:
                print(f"    HELPS:  {', '.join(helps)}")
            if hurts:
                print(f"    HURTS:  {', '.join(hurts)}")

    # Brute-force combinations
    print()
    print("Searching 2^11 combinations...")
    results: list[tuple[tuple[str, ...], int, float, float]] = []
    for r in range(len(FILTER_IDS) + 1):
        for combo in itertools.combinations(FILTER_IDS, r):
            passing = [t for t in evaluated if not any(t.blocked.get(f, False) for f in combo)]
            if len(passing) < min_trades:
                continue
            n, wr, pnl = _stats(passing)
            results.append((combo, n, wr, pnl))

    # Rank by combined metric: WR weight 0.4, normalized PnL 0.6
    pnl_vals = [r[3] for r in results]
    pnl_min, pnl_max = min(pnl_vals), max(pnl_vals)
    pnl_range = pnl_max - pnl_min if pnl_max != pnl_min else 1

    def score(r):
        _, n, wr, pnl = r
        norm_pnl = (pnl - pnl_min) / pnl_range if pnl_range > 0 else 0
        return wr / 100 * 0.4 + norm_pnl * 0.6

    results.sort(key=score, reverse=True)

    print()
    print("TOP 20 COMBINATIONS (by WR*0.4 + norm(PnL)*0.6)")
    print("-" * 60)
    for i, (combo, n, wr, pnl) in enumerate(results[:20]):
        filters_str = ", ".join(combo) if combo else "(none)"
        print(f"  {i+1:2}. N={n:3} WR={wr:.1f}% PnL=${pnl:+.2f}  [{filters_str}]")

    if output_path:
        out = {
            "baseline": {"n": n_b, "wr": wr_b, "pnl": pnl_b},
            "top_50": [
                {"filters": list(c), "n": n, "wr": wr, "pnl": pnl}
                for c, n, wr, pnl in results[:50]
            ],
        }
        Path(output_path).write_text(json.dumps(out, indent=2), encoding="utf-8")
        print()
        print(f"Results saved to {output_path}")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Filter combination optimizer")
    p.add_argument("--days", type=int, default=7, help="Days of trades to analyze")
    p.add_argument("--min-trades", type=int, default=10, help="Min trades per combo")
    p.add_argument("-o", "--output", type=str, help="Output JSON path")
    args = p.parse_args()
    run(days=args.days, min_trades=args.min_trades, output_path=args.output)
