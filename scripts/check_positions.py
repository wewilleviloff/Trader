from bybit_bot.market_data import get_session
from bybit_bot.config import cfg
s = get_session()
r = s.get_positions(category="linear", settleCoin="USDT")
pos = r.get("result", {}).get("list", [])
found = False
for p in pos:
    sz = float(p.get("size", 0))
    if sz > 0:
        found = True
        print(f"{p['symbol']} {p['side']} qty={sz} entry={p.get('avgPrice')} sl={p.get('stopLoss')} tp={p.get('takeProfit')}")
if not found:
    print("No open positions")
