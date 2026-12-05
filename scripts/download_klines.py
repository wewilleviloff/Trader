"""Download historical klines from Bybit to parquet for backtesting.

Uses mainnet (real market data). Saves to data/klines/{symbol}/{interval}.parquet.
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
from pybit.unified_trading import HTTP

from bybit_bot.config import cfg

DATA_DIR = Path("data/klines")
INTERVALS = ("1", "5", "15", "60")
LIMIT_PER_REQUEST = 1000


def _get_session() -> HTTP:
    """Use mainnet for historical data (real market)."""
    return HTTP(testnet=False, demo=False)


def _fetch_klines_chunk(
    session: HTTP,
    symbol: str,
    interval: str,
    end_ms: int,
    limit: int = LIMIT_PER_REQUEST,
) -> pd.DataFrame:
    kwargs: dict = {
        "category": cfg.category,
        "symbol": symbol,
        "interval": interval,
        "limit": limit,
        "end": end_ms,
    }
    resp = session.get_kline(**kwargs)
    rows = resp["result"]["list"]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(
        rows,
        columns=["timestamp", "open", "high", "low", "close", "volume", "turnover"],
    )
    for col in ["open", "high", "low", "close", "volume", "turnover"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    return df


def download_symbol_interval(
    symbol: str,
    interval: str,
    days: int,
) -> pd.DataFrame:
    """Download all klines for symbol/interval over `days` days."""
    session = _get_session()
    end_ms = int(time.time() * 1000)
    interval_ms = {"1": 60_000, "5": 300_000, "15": 900_000, "60": 3_600_000}[interval]
    chunk_ms = LIMIT_PER_REQUEST * interval_ms
    target_start_ms = end_ms - days * 24 * 60 * 60 * 1000

    all_dfs: list[pd.DataFrame] = []
    while end_ms > target_start_ms:
        df = _fetch_klines_chunk(session, symbol, interval, end_ms)
        if df.empty:
            break
        all_dfs.append(df)
        oldest_ts = df["timestamp"].min()
        end_ms = int(oldest_ts) - interval_ms
        time.sleep(0.2)

    if not all_dfs:
        return pd.DataFrame()

    combined = pd.concat(all_dfs, ignore_index=True)
    combined = combined.drop_duplicates(subset=["timestamp"])
    combined = combined.sort_values("timestamp").reset_index(drop=True)
    combined = combined[combined["timestamp"] >= target_start_ms]
    return combined


def run(days: int = 30, symbols: list[str] | None = None) -> None:
    """Download klines for all symbols and intervals."""
    syms = symbols or cfg.aggr_pairs
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    for symbol in syms:
        sym_dir = DATA_DIR / symbol
        sym_dir.mkdir(parents=True, exist_ok=True)
        for interval in INTERVALS:
            print(f"Downloading {symbol} {interval}m...", end=" ", flush=True)
            df = download_symbol_interval(symbol, interval, days)
            if df.empty:
                print("(no data)")
                continue
            out_path = sym_dir / f"{interval}.parquet"
            df.to_parquet(out_path, index=False)
            print(f"{len(df)} candles -> {out_path}")


def main() -> None:
    import argparse
    p = argparse.ArgumentParser(description="Download Bybit klines for backtesting")
    p.add_argument("--days", type=int, default=30, help="Days of history")
    p.add_argument("--symbols", nargs="*", help="Symbols (default: aggr_pairs)")
    args = p.parse_args()
    run(days=args.days, symbols=args.symbols if args.symbols else None)


if __name__ == "__main__":
    main()
