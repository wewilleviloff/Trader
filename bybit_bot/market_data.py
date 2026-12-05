from __future__ import annotations

from typing import Optional

import pandas as pd
from pybit.unified_trading import HTTP

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger

log = get_logger(__name__)

_session: Optional[HTTP] = None


def get_session() -> HTTP:
    global _session
    if _session is None:
        kwargs: dict = {
            "api_key": cfg.api_key,
            "api_secret": cfg.api_secret,
        }
        if cfg.testnet:
            kwargs["testnet"] = True
        elif cfg.is_demo:
            kwargs["demo"] = True
        _session = HTTP(**kwargs)
        log.info("HTTP session created (mode=%s)", cfg.mode)
    return _session


def get_klines(
    symbol: str,
    interval: str = cfg.tf_entry,
    limit: int = cfg.kline_limit,
    start_time: int | None = None,
    end_time: int | None = None,
) -> pd.DataFrame:
    """Fetch klines. If start_time/end_time (ms) provided, returns historical candles."""
    session = get_session()
    kwargs: dict = {
        "category": cfg.category,
        "symbol": symbol,
        "interval": interval,
        "limit": limit,
    }
    if start_time is not None:
        kwargs["start"] = start_time
    if end_time is not None:
        kwargs["end"] = end_time
    resp = session.get_kline(**kwargs)
    rows = resp["result"]["list"]
    df = pd.DataFrame(
        rows,
        columns=["timestamp", "open", "high", "low", "close", "volume", "turnover"],
    )
    for col in ["open", "high", "low", "close", "volume", "turnover"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["timestamp"] = pd.to_datetime(df["timestamp"].astype(int), unit="ms")
    df.sort_values("timestamp", inplace=True)
    df.reset_index(drop=True, inplace=True)
    return df


def get_tickers(symbols: list[str] | None = None) -> list[dict]:
    session = get_session()
    resp = session.get_tickers(category=cfg.category)
    tickers = resp["result"]["list"]
    if symbols:
        symbol_set = set(symbols)
        tickers = [t for t in tickers if t["symbol"] in symbol_set]
    return tickers


def build_dynamic_watchlist() -> list[str]:
    """Build watchlist from top pairs by 24h turnover, filtered by spread.
    Returns [] on error; caller should fall back to static watchlist.
    """
    try:
        tickers = get_tickers(symbols=None)
        candidates: list[tuple[str, float]] = []

        for t in tickers:
            symbol = t.get("symbol", "")
            if not symbol.endswith("USDT"):
                continue

            turnover = float(t.get("turnover24h") or 0)
            if turnover < cfg.watchlist_min_turnover_usd:
                continue

            bid = t.get("bid1Price") or ""
            ask = t.get("ask1Price") or ""
            if not bid or not ask:
                continue
            try:
                bid_f = float(bid)
                ask_f = float(ask)
            except (ValueError, TypeError):
                continue
            mid = (bid_f + ask_f) / 2
            if mid <= 0:
                continue
            spread_pct = (ask_f - bid_f) / mid * 100
            if spread_pct > cfg.watchlist_max_spread_pct:
                continue

            candidates.append((symbol, turnover))

        candidates.sort(key=lambda x: x[1], reverse=True)
        return [s for s, _ in candidates[: cfg.dynamic_watchlist_size]]
    except Exception as e:
        log.debug("build_dynamic_watchlist failed: %s", e)
        return []


def get_orderbook(symbol: str, limit: int = 25) -> dict:
    session = get_session()
    resp = session.get_orderbook(category=cfg.category, symbol=symbol, limit=limit)
    return resp["result"]


def get_orderbook_imbalance(
    symbol: str,
    depth: int | None = None,
) -> tuple[float, float, float] | None:
    """Return (bid_vol, ask_vol, imbalance).
    imbalance = (bid_vol - ask_vol) / (bid_vol + ask_vol), range [-1, 1].
    +1 = all bids, -1 = all asks.
    """
    try:
        depth = depth if depth is not None else cfg.orderbook_depth
        ob = get_orderbook(symbol, limit=depth)
        bids = ob.get("b", [])
        asks = ob.get("a", [])

        bid_vol = sum(float(b[1]) for b in bids[:depth])
        ask_vol = sum(float(a[1]) for a in asks[:depth])
        total = bid_vol + ask_vol
        if total <= 0:
            return None
        imbalance = (bid_vol - ask_vol) / total
        return (bid_vol, ask_vol, imbalance)
    except Exception as e:
        log.debug("Orderbook imbalance failed for %s: %s", symbol, e)
        return None


def get_spread_pct(symbol: str) -> float | None:
    """Return spread as % of mid-price: (ask - bid) / mid * 100."""
    try:
        ob = get_orderbook(symbol, limit=1)
        bids = ob.get("b", [])
        asks = ob.get("a", [])
        if not bids or not asks:
            return None
        bid = float(bids[0][0])
        ask = float(asks[0][0])
        mid = (bid + ask) / 2
        if mid <= 0:
            return None
        return (ask - bid) / mid * 100
    except Exception as e:
        log.debug("Spread fetch failed for %s: %s", symbol, e)
        return None


def get_funding_rate(symbol: str) -> float:
    session = get_session()
    resp = session.get_tickers(category=cfg.category, symbol=symbol)
    items = resp["result"]["list"]
    if items:
        return float(items[0].get("fundingRate", 0))
    return 0.0


def get_wallet_balance() -> float:
    session = get_session()
    resp = session.get_wallet_balance(accountType="UNIFIED")
    coins = resp["result"]["list"][0]["coin"]
    for c in coins:
        if c["coin"] == "USDT":
            return float(c["walletBalance"])
    return 0.0


def get_instrument_info(symbol: str) -> dict:
    session = get_session()
    resp = session.get_instruments_info(category=cfg.category, symbol=symbol)
    items = resp["result"]["list"]
    return items[0] if items else {}


def get_open_interest(
    symbol: str,
    interval_time: str = "1h",
    limit: int = 2,
) -> list[dict]:
    """Fetch open interest history from Bybit.

    Args:
        symbol: e.g. BTCUSDT
        interval_time: 5min, 15min, 30min, 1h, 4h, 1d
        limit: number of data points (newest first)

    Returns:
        List of {openInterest, timestamp} dicts, newest first.
    """
    session = get_session()
    resp = session.get_open_interest(
        category=cfg.category,
        symbol=symbol,
        intervalTime=interval_time,
        limit=limit,
    )
    items = resp.get("result", {}).get("list", [])
    return items


def get_oi_change_pct(
    symbol: str,
    interval_time: str = "1h",
    periods: int = 2,
) -> float | None:
    """Return OI change in percent: (current - previous) / previous.

    Positive = OI rising (new positions), negative = OI falling (unwinding).
    Returns None on error or insufficient data.
    """
    try:
        items = get_open_interest(symbol, interval_time=interval_time, limit=periods)
        if len(items) < periods:
            return None
        oi_now = float(items[0].get("openInterest", 0))
        oi_prev = float(items[1].get("openInterest", 0))
        if oi_prev <= 0:
            return None
        return (oi_now - oi_prev) / oi_prev
    except Exception as e:
        log.debug("OI fetch failed for %s: %s", symbol, e)
        return None
