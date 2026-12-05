import time
from bybit_bot.market_data import get_session
from bybit_bot.config import cfg

s = get_session()
start_ms = int((time.time() - 600) * 1000)
resp = s.get_closed_pnl(category=cfg.category, symbol="", startTime=start_ms, limit=20)
records = resp.get("result", {}).get("list", [])
print(f"Exchange closed PnL (last 10 min): {len(records)} records")
for r in records:
    ts = int(r.get("updatedTime", 0)) / 1000
    t_str = time.strftime("%H:%M:%S", time.localtime(ts)) if ts > 0 else "?"
    print(
        f"  {r['symbol']:10s} {r['side']:4s} "
        f"entry={float(r.get('avgEntryPrice', 0)):.4f} "
        f"exit={float(r.get('avgExitPrice', 0)):.4f} "
        f"pnl={float(r.get('closedPnl', 0)):+.4f} "
        f"qty={r.get('qty', '?')} "
        f"@ {t_str}"
    )
