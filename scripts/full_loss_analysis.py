"""
Full analysis of losing trades — find root causes.
WR target 60%+ but getting mostly losses. Investigate:
- Wrong trend definition?
- Noisy 1m candles hitting SL?
- Should we move to 5m?
"""
import sqlite3
from datetime import datetime
from pathlib import Path
from collections import defaultdict

DB_PATH = Path("logs/trades.db")

def main():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute("""
        SELECT id, symbol, side, entry_price, exit_price, qty, pnl_usd, pnl_pct,
               hold_seconds, closed_by, signal_strength, rsi_at_entry, atr_at_entry,
               entry_time, exit_time
        FROM trades
        WHERE status='closed' AND (trend_direction LIKE 'aggr%%' OR trend_direction='')
        ORDER BY exit_time ASC
    """)
    rows = cur.fetchall()

    wins = [r for r in rows if r["pnl_usd"] >= 0]
    losses = [r for r in rows if r["pnl_usd"] < 0]

    print("=" * 75)
    print("FULL LOSS ANALYSIS — Root Cause Investigation")
    print("=" * 75)
    print(f"\nTotal: {len(rows)} | Wins: {len(wins)} | Losses: {len(losses)}")
    wr = 100 * len(wins) / len(rows) if rows else 0
    print(f"Win Rate: {wr:.1f}% (target 60%+)")
    print(f"Gross profit: ${sum(r['pnl_usd'] for r in wins):.2f}")
    print(f"Gross loss:   ${sum(r['pnl_usd'] for r in losses):.2f}")
    print(f"Net PnL:      ${sum(r['pnl_usd'] for r in rows):.2f}")

    if not losses:
        print("\nNo losses to analyze.")
        conn.close()
        return

    # 1. CLOSED_BY — why did we exit?
    print("\n" + "-" * 75)
    print("1. WHY DID WE EXIT? (closed_by)")
    print("-" * 75)
    by_cb = defaultdict(lambda: {"wins": 0, "losses": 0, "loss_usd": 0})
    for r in rows:
        cb = r["closed_by"] or "unknown"
        if r["pnl_usd"] >= 0:
            by_cb[cb]["wins"] += 1
        else:
            by_cb[cb]["losses"] += 1
            by_cb[cb]["loss_usd"] += r["pnl_usd"]
    for cb in sorted(by_cb.keys(), key=lambda k: -(by_cb[k]["losses"] + by_cb[k]["wins"])):
        d = by_cb[cb]
        print(f"  {cb}: W={d['wins']} L={d['losses']} | loss=${d['loss_usd']:.2f}")

    # 2. HOLD TIME — are losses from quick SL hits?
    print("\n" + "-" * 75)
    print("2. HOLD TIME — Wins vs Losses (noise hypothesis: losses = quick SL?)")
    print("-" * 75)
    bins = [(0, 1), (1, 3), (3, 5), (5, 10), (10, 15), (15, 30), (30, 999)]
    for lo, hi in bins:
        w = [r for r in wins if lo * 60 <= r["hold_seconds"] < hi * 60]
        l = [r for r in losses if lo * 60 <= r["hold_seconds"] < hi * 60]
        if w or l:
            print(f"  {lo:2d}-{hi:3d}m: W={len(w)} L={len(l)} | "
                  f"avg_hold_L={sum(x['hold_seconds'] for x in l)/len(l)/60:.1f}m" if l else f"  {lo:2d}-{hi:3d}m: W={len(w)} L={len(l)}")

    avg_hold_w = sum(r["hold_seconds"] for r in wins) / len(wins) / 60 if wins else 0
    avg_hold_l = sum(r["hold_seconds"] for r in losses) / len(losses) / 60 if losses else 0
    print(f"\n  AVG hold: Wins {avg_hold_w:.1f}m | Losses {avg_hold_l:.1f}m")
    quick_losses = [r for r in losses if r["hold_seconds"] < 3 * 60]
    print(f"  Losses in <3m (likely noise SL): {len(quick_losses)} ({100*len(quick_losses)/len(losses):.0f}%)")

    # 3. EXCHANGE_SL_TP vs AGGR_SL
    print("\n" + "-" * 75)
    print("3. SL HIT: exchange_sl_tp vs aggr_SL")
    print("-" * 75)
    ex_sl = [r for r in losses if r["closed_by"] == "exchange_sl_tp"]
    aggr_sl = [r for r in losses if r["closed_by"] == "aggr_SL"]
    print(f"  exchange_sl_tp (SL on Bybit): {len(ex_sl)} losses")
    print(f"  aggr_SL (bot closed at SL):  {len(aggr_sl)} losses")
    if ex_sl:
        print(f"  exchange_sl avg hold: {sum(r['hold_seconds'] for r in ex_sl)/len(ex_sl)/60:.1f}m")

    # 4. ATR at entry — is SL too tight?
    print("\n" + "-" * 75)
    print("4. ATR AT ENTRY — SL distance vs volatility")
    print("-" * 75)
    # SL = 1.9 * ATR typically. If 1m ATR is small, 1.9*ATR might be < typical 1m wick
    loss_with_atr = [r for r in losses if r["atr_at_entry"] and r["atr_at_entry"] > 0]
    if loss_with_atr:
        for r in loss_with_atr[:5]:
            ep = r["entry_price"]
            atr = r["atr_at_entry"]
            sl_dist = atr * 1.9  # aggr_sl_atr_mult
            sl_pct = sl_dist / ep * 100
            move_to_sl = (ep - r["exit_price"]) / ep * 100 if r["side"] == "Buy" else (r["exit_price"] - ep) / ep * 100
            print(f"  {r['symbol']} {r['side']}: ATR={atr:.4f} | 1.9*ATR={sl_dist:.4f} ({sl_pct:.2f}%) | hold={r['hold_seconds']/60:.1f}m")
        avg_atr_pct = sum(r["atr_at_entry"] and r["atr_at_entry"]/r["entry_price"]*100 or 0 for r in losses) / len(losses)
        print(f"  Avg ATR/price % (losses): {avg_atr_pct:.3f}% | 1.9*ATR ≈ {avg_atr_pct*1.9:.2f}%")

    # 5. SCORE — do high-score trades lose?
    print("\n" + "-" * 75)
    print("5. SCORE — Wins vs Losses by score bracket")
    print("-" * 75)
    for lo, hi in [(80, 95), (95, 105), (105, 120), (120, 150)]:
        w = [r for r in wins if lo <= (r["signal_strength"] or 0) * 100 < hi]
        l = [r for r in losses if lo <= (r["signal_strength"] or 0) * 100 < hi]
        if w or l:
            wr_b = 100 * len(w) / (len(w) + len(l)) if (w or l) else 0
            print(f"  score {lo}-{hi}: W={len(w)} L={len(l)} WR={wr_b:.0f}%")

    # 6. RSI at entry
    print("\n" + "-" * 75)
    print("6. RSI AT ENTRY — Wins vs Losses")
    print("-" * 75)
    for lo, hi in [(35, 45), (45, 50), (50, 60), (60, 75)]:
        w = [r for r in wins if r["rsi_at_entry"] and lo <= r["rsi_at_entry"] < hi]
        l = [r for r in losses if r["rsi_at_entry"] and lo <= r["rsi_at_entry"] < hi]
        if w or l:
            wr_b = 100 * len(w) / (len(w) + len(l)) if (w or l) else 0
            print(f"  RSI {lo}-{hi}: W={len(w)} L={len(l)} WR={wr_b:.0f}%")

    # 7. BY SYMBOL
    print("\n" + "-" * 75)
    print("7. BY SYMBOL — WR and loss")
    print("-" * 75)
    by_sym = defaultdict(lambda: {"wins": 0, "losses": 0, "loss_usd": 0})
    for r in rows:
        s = r["symbol"]
        if r["pnl_usd"] >= 0:
            by_sym[s]["wins"] += 1
        else:
            by_sym[s]["losses"] += 1
            by_sym[s]["loss_usd"] += r["pnl_usd"]
    for s in sorted(by_sym.keys(), key=lambda k: -(by_sym[k]["wins"] + by_sym[k]["losses"])):
        d = by_sym[s]
        n = d["wins"] + d["losses"]
        wr_s = 100 * d["wins"] / n if n else 0
        print(f"  {s}: n={n} WR={wr_s:.0f}% | loss=${d['loss_usd']:.2f}")

    # 8. KEY FINDINGS & RECOMMENDATIONS
    print("\n" + "=" * 75)
    print("8. HYPOTHESES & RECOMMENDATIONS")
    print("=" * 75)
    print("""
  A) 1m NOISE: Entry on 1m, SL from 1m ATR (1.9x). 1m candles are noisy.
     - Single wick can hit SL before price continues in our direction.
     - Swing SL uses 4 x 1m candles = 4 min — very short.
     -> TRY: Use 5m for entry signal + ATR. Fewer signals, less noise.

  B) TREND: 5M/15M gate requires one to be aligned. But 5m can flip quickly.
     - Maybe 1H is not enough — we block when 1H against, but 5m/15m can be false.
     -> TRY: Require BOTH 5m AND 15m aligned (stricter).

  C) SL TOO TIGHT: aggr_sl_atr_mult=1.9. On volatile pairs, 1m ATR may be too small.
     -> TRY: Increase to 2.2-2.5 or use 5m ATR for SL.

  D) CHOP: detect_chop on 1m — ATR ratio < 0.7 or BB width < 0.3.
     - May be too sensitive (1m BB can be narrow often).
     -> TRY: Run chop on 5m instead of 1m.

  E) SURGE BLOCK: Blocks if price moved 0.22% against in 5 candles (1m = 5 min).
     - Good filter but maybe we're blocking valid pullbacks.
     -> TRY: Relax to 0.25-0.28%.

  F) MOVE TO 5m: Use 5m for entry candle (idx = last closed 5m), 5m ATR for SL.
     - Fewer entries, but each has 5x more "confirmed" price action.
     - Less noise, SL less likely to be hit by random wick.
""")

    conn.close()

if __name__ == "__main__":
    main()
