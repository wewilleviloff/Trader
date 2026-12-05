from bybit_bot.market_data import get_session, get_instrument_info

pairs = ["BTCUSDT", "XAUTUSDT", "XAGUSDT", "NEARUSDT"]
s = get_session()

for sym in pairs:
    info = get_instrument_info(sym)
    if info:
        lot = info.get("lotSizeFilter", {})
        price = info.get("priceFilter", {})
        print(
            f"{sym:15s} minQty={lot.get('minOrderQty'):>10s} "
            f"qtyStep={lot.get('qtyStep'):>10s} "
            f"tickSize={price.get('tickSize'):>10s}"
        )
    else:
        print(f"{sym:15s} NOT FOUND!")

    ticker = s.get_tickers(category="linear", symbol=sym)
    t = ticker["result"]["list"][0] if ticker["result"]["list"] else {}
    print(f"{'':15s} price={float(t.get('lastPrice', 0)):>12.4f} spread={float(t.get('ask1Price', 0)) - float(t.get('bid1Price', 0)):.4f}")
    print()
