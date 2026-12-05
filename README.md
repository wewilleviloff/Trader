# Bybit Automated Trading Bot

Automated trading bot for Bybit USDT Perpetual Futures with multi-timeframe strategy.

## Strategy

- **1H** — Trend direction (EMA 50/200 + RSI filter)
- **15M** — Confirmation (Price vs EMA 21 + MACD histogram)
- **5M** — Entry signal (EMA 9/21 crossover + RSI + Volume spike)

## Features

- Dynamic pair selection via momentum scanner
- 5x leverage with ATR-based stop-loss
- Automatic trailing stop (move to breakeven)
- Position timeout auto-close
- Live console dashboard
- Trade logging

## Setup

```bash
# 1. Install Python 3.11+

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure API keys
cp .env.example .env
# Edit .env with your Bybit API key and secret

# 4. Run the bot (Bybit Demo Trading by default)
python -m bybit_bot.main
```

## Configuration

Edit `bybit_bot/config.py` to adjust:

| Parameter | Default | Description |
|-----------|---------|-------------|
| `mode` | `"demo"` | Use `"demo"`, `"testnet"`, or `"live"` with matching API keys |
| `leverage` | `5` | Position leverage |
| `position_size_pct` | `0.10` | 10% of balance per trade |
| `max_positions` | `4` | Maximum simultaneous positions |
| `sl_atr_multiplier` | `2.0` | Stop-loss = 2x ATR |
| `tp_rr_ratio` | `1.5` | Take-profit = 1.5x SL distance |
| `cycle_interval_seconds` | `300` | Bot cycle interval (5 min) |

## Getting Bybit API Keys

1. For the default `"demo"` mode, switch to Demo Trading in your Bybit account and create a demo API key there.
2. To use [Bybit Testnet](https://testnet.bybit.com) instead, create a testnet API key and set `mode` to `"testnet"`.
3. Copy the key and secret into `.env`. Keep this file out of version control.
