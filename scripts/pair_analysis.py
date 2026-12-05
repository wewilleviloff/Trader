"""Analyze Bybit USDT perp pairs: volume, volatility, correlations vs current aggr_pairs."""
from __future__ import annotations

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np
from pybit.unified_trading import HTTP

CURRENT_PAIRS = ["BTCUSDT", "XAUTUSDT", "XAGUSDT", "NEARUSDT"]

def main():
    session = HTTP()

    # 1) Get all USDT perpetual tickers
    print("Fetching all USDT perp tickers...")
    resp = session.get_tickers(category="linear")
    tickers = resp["result"]["list"]

    candidates = []
    for t in tickers:
        symbol = t.get("symbol", "")
        if not symbol.endswith("USDT"):
            continue
        turnover = float(t.get("turnover24h") or 0)
        volume = float(t.get("volume24h") or 0)
        last_price = float(t.get("lastPrice") or 0)
        bid = float(t.get("bid1Price") or 0)
        ask = float(t.get("ask1Price") or 0)
        funding = float(t.get("fundingRate") or 0)

        if last_price <= 0 or turnover < 5_000_000:
            continue
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else last_price
        spread_pct = (ask - bid) / mid * 100 if mid > 0 else 999

        candidates.append({
            "symbol": symbol,
            "price": last_price,
            "turnover_24h": turnover,
            "volume_24h": volume,
            "spread_pct": spread_pct,
            "funding": funding,
        })

    candidates.sort(key=lambda x: x["turnover_24h"], reverse=True)
    print(f"Found {len(candidates)} pairs with turnover > $5M")

    # 2) Fetch 1h klines for top pairs + current pairs for correlation
    top_symbols = []
    seen = set()
    for c in candidates[:80]:
        if c["symbol"] not in seen:
            top_symbols.append(c["symbol"])
            seen.add(c["symbol"])
    for p in CURRENT_PAIRS:
        if p not in seen:
            top_symbols.append(p)
            seen.add(p)

    print(f"\nFetching 1h klines for {len(top_symbols)} pairs...")
    close_data = {}
    atr_data = {}

    for sym in top_symbols:
        try:
            resp = session.get_kline(category="linear", symbol=sym, interval="60", limit=200)
            rows = resp["result"]["list"]
            df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume", "turnover"])
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df.sort_values("ts", inplace=True)
            df.reset_index(drop=True, inplace=True)

            if len(df) < 50:
                continue

            close_data[sym] = df["close"].values[-100:]

            # ATR as % of price (volatility measure)
            tr = pd.concat([
                df["high"] - df["low"],
                (df["high"] - df["close"].shift(1)).abs(),
                (df["low"] - df["close"].shift(1)).abs(),
            ], axis=1).max(axis=1)
            atr14 = tr.rolling(14).mean().iloc[-1]
            price = df["close"].iloc[-1]
            atr_pct = (atr14 / price) * 100 if price > 0 else 0
            atr_data[sym] = atr_pct
        except Exception as e:
            print(f"  Skip {sym}: {e}")

    # 3) Build correlation matrix vs current pairs
    print("\n" + "=" * 80)
    print("CORRELATION ANALYSIS vs CURRENT PAIRS")
    print("=" * 80)

    # Prepare aligned close series
    ref_series = {}
    for p in CURRENT_PAIRS:
        if p in close_data:
            ref_series[p] = close_data[p]

    results = []
    for sym in close_data:
        if sym in CURRENT_PAIRS:
            continue

        corrs = {}
        max_abs_corr = 0
        for ref_sym, ref_vals in ref_series.items():
            min_len = min(len(close_data[sym]), len(ref_vals))
            if min_len < 30:
                continue
            c = np.corrcoef(close_data[sym][-min_len:], ref_vals[-min_len:])[0, 1]
            if np.isnan(c):
                c = 0
            corrs[ref_sym] = c
            max_abs_corr = max(max_abs_corr, abs(c))

        # Also check inter-correlation between this pair and BTC/ETH (market beta)
        btc_corr = corrs.get("BTCUSDT", 0)

        # Find this pair's metadata
        meta = next((c for c in candidates if c["symbol"] == sym), None)
        if not meta:
            continue

        results.append({
            "symbol": sym,
            "turnover": meta["turnover_24h"],
            "spread": meta["spread_pct"],
            "funding": meta["funding"],
            "atr_pct": atr_data.get(sym, 0),
            "corr_BTC": corrs.get("BTCUSDT", 0),
            "corr_XAUT": corrs.get("XAUTUSDT", 0),
            "corr_XAG": corrs.get("XAGUSDT", 0),
            "corr_NEAR": corrs.get("NEARUSDT", 0),
            "max_abs_corr": max_abs_corr,
        })

    # 4) Sort by lowest max correlation (most independent)
    results.sort(key=lambda x: x["max_abs_corr"])

    # Print current pairs info
    print("\n--- CURRENT PAIRS ---")
    for p in CURRENT_PAIRS:
        meta = next((c for c in candidates if c["symbol"] == p), None)
        if meta:
            print(f"  {p:15s} | Turnover: ${meta['turnover_24h']/1e6:>10.1f}M | "
                  f"Spread: {meta['spread_pct']:.4f}% | ATR%: {atr_data.get(p, 0):.3f}% | "
                  f"Funding: {meta['funding']*100:.4f}%")
        else:
            print(f"  {p:15s} | NOT FOUND in top tickers")

    # Cross-correlation between current pairs
    print("\n--- CROSS-CORRELATION (current pairs) ---")
    for i, p1 in enumerate(CURRENT_PAIRS):
        for p2 in CURRENT_PAIRS[i+1:]:
            if p1 in close_data and p2 in close_data:
                min_len = min(len(close_data[p1]), len(close_data[p2]))
                c = np.corrcoef(close_data[p1][-min_len:], close_data[p2][-min_len:])[0, 1]
                tag = "HIGH" if abs(c) > 0.85 else ("MED" if abs(c) > 0.6 else "LOW")
                print(f"  {p1:12s} <-> {p2:12s} : {c:+.3f}  [{tag}]")

    # 5) Best uncorrelated candidates
    print("\n" + "=" * 80)
    print("TOP UNCORRELATED CANDIDATES (sorted by lowest max|corr| with current pairs)")
    print("=" * 80)
    print(f"{'Symbol':15s} | {'Turnover':>12s} | {'Spread%':>8s} | {'ATR%':>6s} | "
          f"{'Fund%':>7s} | {'corrBTC':>8s} | {'corrXAUT':>9s} | {'corrXAG':>9s} | "
          f"{'corrNEAR':>9s} | {'MaxCorr':>8s}")
    print("-" * 130)

    shown = 0
    for r in results:
        if r["spread"] > 0.05:
            continue
        if abs(r["funding"]) > 0.001:
            continue
        if r["atr_pct"] < 0.1:
            continue
        print(f"{r['symbol']:15s} | ${r['turnover']/1e6:>10.1f}M | {r['spread']:>7.4f}% | "
              f"{r['atr_pct']:>5.3f}% | {r['funding']*100:>6.4f}% | "
              f"{r['corr_BTC']:>+7.3f} | {r['corr_XAUT']:>+8.3f} | {r['corr_XAG']:>+8.3f} | "
              f"{r['corr_NEAR']:>+8.3f} | {r['max_abs_corr']:>7.3f}")
        shown += 1
        if shown >= 40:
            break

    # 6) Group by asset class / sector
    print("\n" + "=" * 80)
    print("SECTOR ANALYSIS — LOW-CORR PAIRS BY CATEGORY")
    print("=" * 80)

    sectors = {
        "DeFi": ["UNIUSDT", "AAVEUSDT", "MKRUSDT", "SUSHIUSDT", "COMPUSDT", "CRVUSDT",
                  "1INCHUSDT", "DYDXUSDT", "JUPUSDT", "PENDLEUSDT", "ENAUSDT"],
        "L1/L2": ["SUIUSDT", "APTUSDT", "SEIUSDT", "TIAUSDT", "INJUSDT", "TONUSDT",
                   "KASUSDT", "STXUSDT", "MANTAUSDT", "ZETAUSDT"],
        "AI/Compute": ["RENDERUSDT", "FETUSDT", "TAOUSDT", "ARUSDT", "IOTAUSDT", "ARKMUSDT"],
        "Gaming/Metaverse": ["IMXUSDT", "AXSUSDT", "SANDUSDT", "GALAUSDT", "PIXELUSDT",
                             "BEAMUSDT", "RONUSDT"],
        "Meme": ["PEPEUSDT", "SHIBUSDT", "FLOKIUSDT", "BONKUSDT", "WIFUSDT", "MEMEUSDT",
                 "BRETTUSDT", "TRUMPUSDT"],
        "Infrastructure": ["LINKUSDT", "GRTUSDT", "FILUSDT", "ARUSDT", "PYTHUSDT"],
        "Commodities/RWA": ["XAUTUSDT", "ONDOUSDT", "MANTRAUSDT"],
    }

    for sector, symbols in sectors.items():
        sector_results = [r for r in results if r["symbol"] in symbols and r["spread"] <= 0.05]
        if not sector_results:
            continue
        sector_results.sort(key=lambda x: x["max_abs_corr"])
        print(f"\n  [{sector}]")
        for r in sector_results[:5]:
            print(f"    {r['symbol']:15s} | Turnover ${r['turnover']/1e6:>8.1f}M | "
                  f"ATR {r['atr_pct']:.3f}% | MaxCorr {r['max_abs_corr']:.3f} | "
                  f"BTC={r['corr_BTC']:+.2f} XAUT={r['corr_XAUT']:+.2f}")

    # 7) Optimal portfolio suggestions
    print("\n" + "=" * 80)
    print("RECOMMENDED ADDITIONS (low corr + good liquidity + decent volatility)")
    print("=" * 80)

    good = [r for r in results
            if r["max_abs_corr"] < 0.75
            and r["spread"] <= 0.04
            and r["turnover"] >= 20_000_000
            and r["atr_pct"] >= 0.15
            and abs(r["funding"]) <= 0.001]
    good.sort(key=lambda x: (-x["turnover"], x["max_abs_corr"]))

    for i, r in enumerate(good[:15], 1):
        print(f"  {i:2d}. {r['symbol']:15s} | Turnover ${r['turnover']/1e6:>8.1f}M | "
              f"ATR {r['atr_pct']:.3f}% | MaxCorr {r['max_abs_corr']:.3f} | "
              f"Spread {r['spread']:.4f}% | "
              f"BTC={r['corr_BTC']:+.2f} XAUT={r['corr_XAUT']:+.2f} "
              f"XAG={r['corr_XAG']:+.2f} NEAR={r['corr_NEAR']:+.2f}")

    # 8) Show pairs that are NEGATIVELY correlated to BTC (hedges)
    print("\n" + "=" * 80)
    print("ANTI-CORRELATED TO BTC (potential hedges)")
    print("=" * 80)
    anti_btc = [r for r in results if r["corr_BTC"] < -0.3
                and r["spread"] <= 0.05 and r["turnover"] >= 10_000_000]
    anti_btc.sort(key=lambda x: x["corr_BTC"])
    for r in anti_btc[:10]:
        print(f"  {r['symbol']:15s} | corrBTC={r['corr_BTC']:+.3f} | "
              f"Turnover ${r['turnover']/1e6:>8.1f}M | ATR {r['atr_pct']:.3f}%")

    if not anti_btc:
        print("  (none found with corr < -0.3)")

    print("\n" + "=" * 80)
    print("DONE")

if __name__ == "__main__":
    main()
