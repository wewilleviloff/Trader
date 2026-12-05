"""Analyze why few trades - Buy and Sell, all pairs, all block reasons."""
import re
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict

LOG_PATH = Path("logs/bot.log")

def main():
    if not LOG_PATH.exists():
        print("No bot.log")
        return

    cutoff = datetime.now() - timedelta(hours=48)
    def _dd():
        return defaultdict(int)
    blocks = defaultdict(_dd)  # reason -> {Buy: n, Sell: n, both: n}
    by_pair = defaultdict(lambda: defaultdict(int))  # pair -> {reason: n}
    rsi_buy = []
    rsi_sell = []
    signals_buy = 0
    signals_sell = 0
    entries_buy = 0
    entries_sell = 0

    for line in open(LOG_PATH, encoding="utf-8", errors="replace"):
        if "2026" not in line[:20]:
            continue
        try:
            ts = datetime.strptime(line[:19], "%Y-%m-%d %H:%M:%S")
            if ts < cutoff:
                continue
        except Exception:
            continue

        # Direction from context
        is_buy = "Buy" in line and ("block" in line or "dir=long" in line or "SIGNAL Buy" in line)
        is_sell = "Sell" in line and ("block" in line or "dir=short" in line or "SIGNAL Sell" in line)
        if "blocking Buy" in line:
            is_buy, is_sell = True, False
        elif "blocking Sell" in line:
            is_buy, is_sell = False, True

        # Extract pair
        m = re.search(r"AGGR (\w+):", line)
        pair = m.group(1) if m else "?"

        # Block reasons
        if "SURGE BLOCK" in line:
            r = "SURGE BLOCK"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
            by_pair[pair][r] += 1
        elif "IMPULSE_RSI" in line or "1H RSI" in line:
            r = "IMPULSE_RSI"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
            by_pair[pair][r] += 1
        elif "1h_block" in line or "1H block" in line:
            r = "1H_block"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
            by_pair[pair][r] += 1
        elif "CHOP" in line:
            r = "CHOP"
            blocks[r]["both"] += 1
            by_pair[pair][r] += 1
        elif "gate_block" in line or "no downtrend" in line or "no uptrend" in line:
            r = "gate_block (5M/15M)"
            if "Sell" in line or "short" in line:
                blocks[r]["Sell"] += 1
            elif "Buy" in line or "long" in line:
                blocks[r]["Buy"] += 1
            by_pair[pair][r] += 1
        elif "score_block" in line or "score " in line and "skipping" in line:
            r = "score_block"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
        elif "chase skip" in line:
            r = "chase_block (EMA dist)"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
        elif "STRONG CANDLE" in line or "strong_candle" in line:
            r = "strong_candle"
            if is_buy:
                blocks[r]["Buy"] += 1
            elif is_sell:
                blocks[r]["Sell"] += 1
        elif "whale" in line and "block" in line:
            r = "whale_block"
            blocks[r]["both"] += 1
        elif "ATR EXHAUSTION" in line:
            r = "atr_exhaustion"
            blocks[r]["both"] += 1
        elif "session_block" in line:
            r = "session_block"
            blocks[r]["both"] += 1
        elif "mutex" in line:
            r = "mutex"
            blocks[r]["both"] += 1
        elif "Sell blocked" in line:
            r = "Sell_blocked (trend)"
            blocks[r]["Sell"] += 1
            by_pair[pair][r] += 1
        elif "Buy blocked" in line:
            r = "Buy_blocked (trend)"
            blocks[r]["Buy"] += 1
            by_pair[pair][r] += 1

        # RSI from SIGNAL
        if "AGGR SIGNAL" in line and "RSI" in line:
            mr = re.search(r"RSI (\d+\.?\d*)", line)
            if mr:
                rsi = float(mr.group(1))
                if "Buy" in line:
                    rsi_buy.append(rsi)
                    signals_buy += 1
                elif "Sell" in line:
                    rsi_sell.append(rsi)
                    signals_sell += 1

        # Actual entries
        if "AGGR OPENED" in line or "OPEN Buy" in line or "OPEN Sell" in line:
            if "Buy" in line:
                entries_buy += 1
            elif "Sell" in line:
                entries_sell += 1

    # Report
    print("=" * 70)
    print("ANALYSIS: WHY FEW TRADES (last 48h)")
    print("=" * 70)

    print("\n--- ENTRIES ---")
    print(f"  Buy entries:  {entries_buy}")
    print(f"  Sell entries: {entries_sell}")
    print(f"  Buy signals (with RSI): {signals_buy}")
    print(f"  Sell signals (with RSI): {signals_sell}")

    print("\n--- BLOCK REASONS (Buy vs Sell) ---")
    for reason in sorted(blocks.keys(), key=lambda r: -(blocks[r].get("Buy", 0) + blocks[r].get("Sell", 0) + blocks[r].get("both", 0) * 2)):
        d = blocks[reason]
        b = d.get("Buy", 0)
        s = d.get("Sell", 0)
        both = d.get("both", 0)
        total = b + s + both
        if total == 0:
            continue
        parts = []
        if b: parts.append(f"Buy:{b}")
        if s: parts.append(f"Sell:{s}")
        if both: parts.append(f"both:{both}")
        print(f"  {reason}: {', '.join(parts)} (total {total})")

    print("\n--- RSI ZONES (signals that reached SIGNAL stage) ---")
    print("\n  BUY (aggr_rsi_long: 35-45 allowed, 45-65 blocked):")
    if rsi_buy:
        zones = [(35, 45, "allowed"), (45, 50, "blocked"), (50, 65, "blocked"), (65, 100, "blocked")]
        for lo, hi, tag in zones:
            n = sum(1 for r in rsi_buy if lo <= r < hi)
            if n > 0:
                print(f"    RSI {lo}-{hi} ({tag}): {n}")
        print(f"    Total: {len(rsi_buy)}")
    else:
        print("    No Buy signals with RSI")

    print("\n  SELL (aggr_rsi_short: 60-75 allowed, <56 blocked, 56-60 dead):")
    if rsi_sell:
        zones = [(30, 45, "blocked"), (45, 56, "blocked"), (56, 60, "dead"), (60, 75, "allowed"), (75, 100, "blocked")]
        for lo, hi, tag in zones:
            n = sum(1 for r in rsi_sell if lo <= r < hi)
            if n > 0:
                print(f"    RSI {lo}-{hi} ({tag}): {n}")
        print(f"    Total: {len(rsi_sell)}")
    else:
        print("    No Sell signals with RSI")

    print("\n--- BLOCKS BY PAIR ---")
    for pair in sorted(by_pair.keys()):
        d = by_pair[pair]
        total = sum(d.values())
        if total < 3:
            continue
        top = sorted(d.items(), key=lambda x: -x[1])[:3]
        print(f"  {pair}: total={total} | top: {', '.join(f'{r}:{n}' for r,n in top)}")

    print("\n--- CONFIG REMINDER ---")
    print("""
  Buy:  RSI 35-45 allowed (block_low=45), 5M or 15M must be up, 1H up for block symbols
  Sell: RSI 60-75 allowed (block_low=45, block_high=56), 5M or 15M must be down, 1H down
  Sell: aggr_impulse_short_rsi_max=50 — block Sell when 1H RSI > 50
  Both: SURGE BLOCK if price moved >0.22% against in 5 candles
  Both: max_same_direction_buy=2, max_same_direction_sell=1
""")

if __name__ == "__main__":
    main()
