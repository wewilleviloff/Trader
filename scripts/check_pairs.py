"""Fetch top USDT perpetual pairs by volume from Bybit and check correlations."""
import time
from bybit_bot.market_data import get_session
from bybit_bot.config import cfg

s = get_session()

tickers = s.get_tickers(category="linear")["result"]["list"]
usdt_perps = [
    t for t in tickers
    if t["symbol"].endswith("USDT")
    and float(t.get("turnover24h", 0)) > 1_000_000
]
usdt_perps.sort(key=lambda t: float(t.get("turnover24h", 0)), reverse=True)

print(f"Top USDT perpetuals by 24h volume (>{1}M turnover):\n")
print(f"{'#':>3} {'Symbol':15s} {'Price':>12} {'24h Vol':>15} {'24h Chg%':>10}")
print("-" * 60)
for i, t in enumerate(usdt_perps[:40], 1):
    sym = t["symbol"]
    price = float(t.get("lastPrice", 0))
    vol = float(t.get("turnover24h", 0))
    chg = float(t.get("price24hPcnt", 0)) * 100
    print(f"{i:>3} {sym:15s} {price:>12.4f} {vol:>15,.0f} {chg:>+9.2f}%")

our_pairs = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]
print(f"\n--- Correlation check (24h % change) ---")
our_chg = {}
for t in tickers:
    if t["symbol"] in our_pairs:
        our_chg[t["symbol"]] = float(t.get("price24hPcnt", 0)) * 100

print("\nOur pairs:")
for sym, chg in our_chg.items():
    print(f"  {sym}: {chg:+.2f}%")

avg_chg = sum(our_chg.values()) / len(our_chg) if our_chg else 0
print(f"\n  Average: {avg_chg:+.2f}% (all move together = HIGH correlation)")

print("\n--- Potential LOW-correlation pairs ---")
print("(Looking for pairs whose 24h change diverges from BTC)\n")
btc_chg = our_chg.get("BTCUSDT", 0)
candidates = []
for t in usdt_perps[:60]:
    sym = t["symbol"]
    chg = float(t.get("price24hPcnt", 0)) * 100
    vol = float(t.get("turnover24h", 0))
    diff = abs(chg - btc_chg)
    if sym not in our_pairs and vol > 5_000_000:
        candidates.append((sym, chg, diff, vol))

candidates.sort(key=lambda x: x[2], reverse=True)
print(f"{'Symbol':15s} {'24h Chg':>10} {'vs BTC diff':>12} {'Volume':>15}")
print("-" * 55)
for sym, chg, diff, vol in candidates[:20]:
    marker = " <-- counter" if (chg > 0) != (btc_chg > 0) else ""
    print(f"{sym:15s} {chg:>+9.2f}% {diff:>11.2f}% {vol:>15,.0f}{marker}")
