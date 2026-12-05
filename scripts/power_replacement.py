"""Find replacement candidates — correlation vs current aggr pairs."""
from __future__ import annotations
import pandas as pd
import numpy as np
from pybit.unified_trading import HTTP

KEEP_PAIRS = ["BTCUSDT", "XAUTUSDT", "NEARUSDT", "DOTUSDT", "1000PEPEUSDT", "HBARUSDT"]

ESTABLISHED = [
    "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT",
    "AVAXUSDT", "DOTUSDT", "LTCUSDT", "BCHUSDT", "ATOMUSDT", "FILUSDT",
    "AAVEUSDT", "UNIUSDT", "MATICUSDT", "ETCUSDT", "XLMUSDT", "TRXUSDT",
    "ICPUSDT", "APTUSDT", "SUIUSDT", "TONUSDT", "INJUSDT",
    "MKRUSDT", "ZECUSDT", "GALAUSDT", "AXSUSDT", "XMRUSDT",
    "ONDOUSDT", "SEIUSDT", "TIAUSDT",
]

def main():
    session = HTTP()

    print("Fetching tickers...")
    resp = session.get_tickers(category="linear")
    tickers = resp["result"]["list"]
    ticker_map = {t["symbol"]: t for t in tickers}

    all_syms = list(set(KEEP_PAIRS + ESTABLISHED))
    all_syms = [s for s in all_syms if s in ticker_map]

    print(f"Fetching 1h klines for {len(all_syms)} pairs...")
    close_data = {}
    atr_data = {}

    for sym in all_syms:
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
            tr = pd.concat([
                df["high"] - df["low"],
                (df["high"] - df["close"].shift(1)).abs(),
                (df["low"] - df["close"].shift(1)).abs(),
            ], axis=1).max(axis=1)
            atr14 = tr.rolling(14).mean().iloc[-1]
            price = df["close"].iloc[-1]
            atr_data[sym] = (atr14 / price) * 100 if price > 0 else 0
        except Exception as e:
            print(f"  Skip {sym}: {e}")

    print("\n" + "=" * 90)
    print("REPLACEMENT CANDIDATES — correlation vs current aggr pairs")
    print("=" * 90)

    results = []
    for sym in ESTABLISHED:
        if sym in KEEP_PAIRS or sym not in close_data:
            continue

        t = ticker_map.get(sym, {})
        turnover = float(t.get("turnover24h", 0))
        funding = float(t.get("fundingRate", 0))
        bid = float(t.get("bid1Price", 0))
        ask = float(t.get("ask1Price", 0))
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else 1
        spread = (ask - bid) / mid * 100 if mid > 0 else 999

        corrs = {}
        max_abs = 0
        for ref in KEEP_PAIRS:
            if ref not in close_data:
                continue
            ml = min(len(close_data[sym]), len(close_data[ref]))
            if ml < 30:
                continue
            c = np.corrcoef(close_data[sym][-ml:], close_data[ref][-ml:])[0, 1]
            if np.isnan(c):
                c = 0
            corrs[ref] = c
            max_abs = max(max_abs, abs(c))

        results.append({
            "symbol": sym,
            "turnover": turnover,
            "spread": spread,
            "funding": funding,
            "atr_pct": atr_data.get(sym, 0),
            "max_abs_corr": max_abs,
            "corrs": corrs,
        })

    results.sort(key=lambda x: (-x["turnover"], x["max_abs_corr"]))

    print(f"\n{'Symbol':15s} | {'Turnover':>12s} | {'Spread':>7s} | {'ATR%':>6s} | "
          f"{'MaxCorr':>8s} | {'BTC':>6s} | {'XAUT':>6s} | {'NEAR':>6s} | "
          f"{'DOT':>6s} | {'PEPE':>6s} | {'HBAR':>6s}")
    print("-" * 120)

    for r in results:
        if r["spread"] > 0.05 or r["turnover"] < 5_000_000:
            continue
        c = r["corrs"]
        tag = "***" if r["max_abs_corr"] < 0.6 and r["turnover"] >= 30_000_000 and r["atr_pct"] >= 0.8 else ""
        print(f"{r['symbol']:15s} | ${r['turnover']/1e6:>10.1f}M | {r['spread']:>6.4f}% | "
              f"{r['atr_pct']:>5.3f}% | {r['max_abs_corr']:>7.3f} | "
              f"{c.get('BTCUSDT',0):>+5.2f} | {c.get('XAUTUSDT',0):>+5.2f} | "
              f"{c.get('NEARUSDT',0):>+5.2f} | {c.get('DOTUSDT',0):>+5.2f} | "
              f"{c.get('1000PEPEUSDT',0):>+5.2f} | {c.get('HBARUSDT',0):>+5.2f} {tag}")

    # Cross-correlation of keep pairs
    print("\n" + "=" * 90)
    print("CROSS-CORRELATION (current 6 pairs without POWER)")
    print("=" * 90)
    for i, p1 in enumerate(KEEP_PAIRS):
        for p2 in KEEP_PAIRS[i+1:]:
            if p1 in close_data and p2 in close_data:
                ml = min(len(close_data[p1]), len(close_data[p2]))
                c = np.corrcoef(close_data[p1][-ml:], close_data[p2][-ml:])[0, 1]
                tag = "HIGH" if abs(c) > 0.85 else ("MED" if abs(c) > 0.6 else "LOW")
                print(f"  {p1:15s} <-> {p2:15s} : {c:+.3f}  [{tag}]")

if __name__ == "__main__":
    main()
