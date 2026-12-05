from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger
from bybit_bot.market_data import (
    build_dynamic_watchlist,
    get_klines,
    get_tickers,
    get_funding_rate,
)

log = get_logger(__name__)


@dataclass
class PairScore:
    symbol: str
    volume_ratio: float
    momentum: float
    volatility: float
    funding: float
    score: float


def _volume_ratio(df) -> float:
    if len(df) < 21:
        return 0.0
    avg_vol = df["volume"].iloc[-21:-1].mean()
    cur_vol = df["volume"].iloc[-1]
    return cur_vol / avg_vol if avg_vol > 0 else 0.0


def _momentum(df) -> float:
    if len(df) < 4:
        return 0.0
    price_before = df["close"].iloc[-4]
    price_now = df["close"].iloc[-1]
    return ((price_now - price_before) / price_before) * 100 if price_before > 0 else 0.0


def _volatility(df) -> float:
    if len(df) < 15:
        return 0.0
    import pandas_ta as ta
    atr = ta.atr(df["high"], df["low"], df["close"], length=14)
    if atr is None or atr.iloc[-1] != atr.iloc[-1]:
        return 0.0
    return (atr.iloc[-1] / df["close"].iloc[-1]) * 100


def check_correlation(
    symbol: str,
    existing_symbols: list[str],
    direction: str,
    existing_directions: dict[str, str] | None = None,
) -> bool:
    """Return True if correlated position in same direction exists (should skip)."""
    if not cfg.use_correlation_filter or not existing_symbols:
        return False

    try:
        df_new = get_klines(symbol, interval=cfg.tf_trend, limit=100)
        if df_new.empty or len(df_new) < 30:
            return False
    except Exception:
        return False

    for ex_sym in existing_symbols:
        if ex_sym == symbol:
            continue
        try:
            df_ex = get_klines(ex_sym, interval=cfg.tf_trend, limit=100)
            if df_ex.empty or len(df_ex) < 30:
                continue
        except Exception:
            continue

        min_len = min(len(df_new), len(df_ex))
        corr = df_new["close"].iloc[-min_len:].corr(df_ex["close"].iloc[-min_len:])

        if corr != corr:  # NaN check
            continue

        same_dir = True
        if existing_directions and ex_sym in existing_directions:
            ex_dir = "long" if existing_directions[ex_sym] == "Buy" else "short"
            same_dir = (ex_dir == direction) or (
                (ex_dir == "long" and direction == "long") or
                (ex_dir == "short" and direction == "short")
            )

        if abs(corr) > cfg.max_correlation and same_dir:
            log.info(
                "Correlation filter: %s <-> %s corr=%.2f (>%.2f), same direction — skip",
                symbol, ex_sym, corr, cfg.max_correlation,
            )
            return True

    return False


def scan_pairs(
    watchlist: list[str] | None = None,
    top_n: int = cfg.scanner_top_n,
) -> list[PairScore]:
    if cfg.use_dynamic_watchlist:
        symbols = build_dynamic_watchlist()
        if not symbols:
            log.warning("Dynamic watchlist empty, falling back to static")
            symbols = cfg.watchlist
        elif symbols:
            log.info("Dynamic watchlist: %s", ", ".join(symbols))
    else:
        symbols = watchlist or cfg.watchlist

    scores: list[PairScore] = []

    tickers = get_tickers(symbols)
    ticker_map = {t["symbol"]: t for t in tickers}

    for symbol in symbols:
        try:
            df = get_klines(symbol, interval=cfg.tf_entry, limit=50)
            if df.empty or len(df) < 21:
                continue

            vol_r = _volume_ratio(df)
            mom = _momentum(df)
            vol_pct = _volatility(df)

            funding = 0.0
            try:
                funding = get_funding_rate(symbol)
            except Exception:
                pass

            if abs(funding) > cfg.funding_rate_limit:
                log.debug("%s skipped: extreme funding %.4f", symbol, funding)
                continue

            composite = (vol_r * 0.4) + (abs(mom) * 0.4) + (vol_pct * 0.2)

            scores.append(PairScore(
                symbol=symbol,
                volume_ratio=round(vol_r, 2),
                momentum=round(mom, 4),
                volatility=round(vol_pct, 4),
                funding=funding,
                score=round(composite, 4),
            ))
        except Exception as e:
            log.warning("Scanner error for %s: %s", symbol, e)

    scores.sort(key=lambda s: s.score, reverse=True)
    top = scores[:top_n]

    if cfg.pinned_pairs:
        top_symbols = {s.symbol for s in top}
        score_map = {s.symbol: s for s in scores}
        for pin in cfg.pinned_pairs:
            if pin not in top_symbols:
                if pin in score_map:
                    top.append(score_map[pin])
                else:
                    top.append(PairScore(pin, 0.0, 0.0, 0.0, 0.0, 0.0))

    if top:
        log.info(
            "Scanner top %d+pinned: %s",
            top_n,
            ", ".join(f"{s.symbol}({s.score})" for s in top),
        )
    return top
