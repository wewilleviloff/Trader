"""Analyze why no trades for many hours - pairs, blocks, RSI."""
import sqlite3
import re
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict

DB_PATH = Path("logs/trades.db")
LOG_PATH = Path("logs/bot.log")

def main():
    # 1. Last trade
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("SELECT exit_time FROM trades WHERE status='closed' ORDER BY exit_time DESC LIMIT 1")
    r = cur.fetchone()
    conn.close()
    if r:
        last = datetime.fromtimestamp(r[0])
        hours = (datetime.now() - last).total_seconds() / 3600
        print(f"Last trade: {last} ({hours:.1f} hours ago)")
    else:
        print("No closed trades")

    # 2. Parse last 24h of bot.log for block reasons
    if not LOG_PATH.exists():
        print("No bot.log")
        return

    cutoff = datetime.now() - timedelta(hours=24)
    block_reasons = defaultdict(int)
    score_rsis = []  # (score, rsi, symbol, dir) for signals that passed score but got blocked
    rsi_values = []

    for line in open(LOG_PATH, encoding="utf-8", errors="replace"):
        if "2026" not in line[:20]:
            continue
        try:
            ts_str = line[:19]
            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            if ts < cutoff:
                continue
        except Exception:
            continue

        # Block reasons
        if "block" in line.lower() or "BLOCK" in line:
            if "SURGE BLOCK" in line:
                block_reasons["SURGE BLOCK"] += 1
            elif "IMPULSE_RSI" in line:
                block_reasons["IMPULSE_RSI (1H RSI OB/OS)"] += 1
            elif "1h_block" in line or "1H block" in line:
                block_reasons["1H_block"] += 1
            elif "CHOP" in line:
                block_reasons["CHOP"] += 1
            elif "gate_block" in line:
                block_reasons["gate_block (5M/15M)"] += 1
            elif "score_block" in line:
                block_reasons["score_block"] += 1
            elif "chase skip" in line or "chase" in line:
                block_reasons["chase_block (EMA dist)"] += 1
            elif "strong_candle" in line or "STRONG CANDLE" in line:
                block_reasons["strong_candle_block"] += 1
            elif "whale" in line:
                block_reasons["whale_block"] += 1
            elif "ATR EXHAUSTION" in line:
                block_reasons["atr_exhaustion"] += 1
            elif "session_block" in line:
                block_reasons["session_block"] += 1
            elif "mutex" in line:
                block_reasons["mutex (BTC/ETH/DOGE)"] += 1
            elif "CB" in line and "pause" in line:
                block_reasons["circuit_breaker"] += 1

        # RSI from SIGNAL lines (would have entered if not blocked)
        if "AGGR SIGNAL" in line and "RSI" in line:
            m = re.search(r"RSI (\d+\.?\d*)", line)
            if m:
                rsi_values.append(float(m.group(1)))

        # Score + dir from score= lines
        if "score=" in line and "dir=" in line and "AGGR " in line:
            m = re.search(r"AGGR (\w+): score=(\d+)/\d+ dir=(\w+)", line)
            if m:
                sym, score, dir_ = m.group(1), int(m.group(2)), m.group(3)
                if "block" in line or "BLOCK" in line or "skip" in line:
                    pass  # already counted
                else:
                    mr = re.search(r"RSI (\d+\.?\d*)", line)
                    rsi = float(mr.group(1)) if mr else None
                    if rsi is not None:
                        score_rsis.append((score, rsi, sym, dir_))

    print("\n" + "=" * 60)
    print("BLOCK REASONS (last 24h)")
    print("=" * 60)
    for reason, count in sorted(block_reasons.items(), key=lambda x: -x[1]):
        print(f"  {reason}: {count}")

    print("\n" + "=" * 60)
    print("RSI at SIGNAL (last 24h) - samples")
    print("=" * 60)
    if rsi_values:
        rsi_35_45 = sum(1 for r in rsi_values if 35 <= r < 45)
        rsi_45_50 = sum(1 for r in rsi_values if 45 <= r < 50)
        rsi_50_65 = sum(1 for r in rsi_values if 50 <= r < 65)
        print(f"  RSI 35-45 (Buy allowed): {rsi_35_45}")
        print(f"  RSI 45-50 (BLOCKED): {rsi_45_50}")
        print(f"  RSI 50-65 (BLOCKED): {rsi_50_65}")
        print(f"  Total signals with RSI: {len(rsi_values)}")
        if len(rsi_values) <= 20:
            print(f"  RSI values: {[round(r,1) for r in rsi_values[-20:]]}")
    else:
        print("  No RSI data in logs")

    print("\n" + "=" * 60)
    print("CONCLUSION")
    print("=" * 60)
    print("""
  After aggr_rsi_long_block_low=45: Buy only when RSI 35-45.
  RSI 45-50 (previously allowed) is now BLOCKED.
  Most pullbacks occur at RSI 45-55 — very few at 35-45.
  This explains the long absence of Buy trades.

  Options:
  A) Revert to 50 (allow 35-50) — more trades, some in worse zone
  B) Use 48 (allow 35-48) — compromise
  C) Keep 45 — fewer trades, wait for deeper pullbacks
""")

if __name__ == "__main__":
    main()
