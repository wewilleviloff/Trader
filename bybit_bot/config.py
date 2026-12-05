from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(_ENV_PATH)


@dataclass
class TradingConfig:
    # --- API credentials (loaded from .env) ---
    api_key: str = field(default_factory=lambda: os.getenv("BYBIT_API_KEY", ""))
    api_secret: str = field(default_factory=lambda: os.getenv("BYBIT_API_SECRET", ""))

    # --- Environment: "testnet", "demo", or "live" ---
    mode: str = "demo"

    @property
    def testnet(self) -> bool:
        return self.mode == "testnet"

    @property
    def is_demo(self) -> bool:
        return self.mode == "demo"

    @property
    def is_live(self) -> bool:
        return self.mode == "live"

    @property
    def is_real_data(self) -> bool:
        """Demo and live use real market data."""
        return self.mode in ("demo", "live")

    # --- Leverage & sizing ---
    leverage: int = 5
    position_size_pct: float = 0.10  # 10 % of wallet per trade
    max_positions: int = 4
    max_exposure_pct: float = 0.40   # total margin < 40 % of balance
    max_position_usd: float = 200.0  # hard cap on single position margin in USD

    # --- Risk ---
    sl_atr_multiplier: float = 2.0   # SL = 2.0 x ATR from entry
    sl_atr_multiplier_high_vol: float = 2.0  # wider SL when ATR/price > 2%
    sl_high_vol_atr_pct: float = 2.0  # ATR/price > this % = high volatility
    sl_min_distance_pct: float = 0.5  # min SL distance as % of price (avoids tiny stops on volatile pairs)
    tp_rr_ratio: float = 1.2         # TP = 1.2 x SL distance (more realistic)

    # --- Timeframes (Bybit interval strings) ---
    tf_entry: str = "5"
    tf_confirm: str = "15"
    tf_trend: str = "60"
    kline_limit: int = 200           # candles to fetch per request

    # --- Indicator parameters ---
    ema_fast: int = 9
    ema_slow: int = 21
    macd_fast: int = 8
    macd_slow: int = 17
    macd_signal: int = 9
    ema_trend_fast: int = 50
    ema_trend_slow: int = 200
    rsi_period: int = 14
    atr_period: int = 14
    volume_sma_period: int = 20

    # --- ADX (market regime filter) ---
    adx_period: int = 14
    adx_min_trend: float = 15.0      # ADX < this = flat market, skip

    # --- Strategy filters ---
    rsi_long_max: float = 72.0
    rsi_long_min: float = 25.0
    rsi_short_max: float = 75.0
    rsi_short_min: float = 32.0
    rsi_trend_overbought: float = 80.0
    rsi_trend_oversold: float = 20.0

    # --- RSI divergence ---
    use_divergence: bool = True
    divergence_lookback: int = 20

    # --- Support / Resistance ---
    use_sr_levels: bool = True
    sr_min_distance_atr: float = 1.0  # skip entry if S/R closer than 1 ATR

    # --- Trailing stop & partial TP ---
    trailing_breakeven_rr: float = 1.0  # move SL to BE after 1x RR profit
    partial_tp_pct: float = 0.5         # close 50% at partial_tp_rr
    partial_tp_rr: float = 1.0          # partial TP at 1x RR
    profit_target_close_usd: float = 30.0  # partial close when profit >= $30 (lock in gains)
    trailing_step_rr: float = 0.5       # trail SL by 0.5x RR steps after BE

    # --- Stale profit close (time-decaying TP) ---
    use_stale_profit_close: bool = True
    stale_tier1_minutes: float = 10.0    # after 10 min: close if profit >= 30% of TP distance
    stale_tier1_tp_pct: float = 0.30
    stale_tier2_minutes: float = 15.0    # after 15 min: close if profit >= 15% of TP distance
    stale_tier2_tp_pct: float = 0.15
    stale_tier3_minutes: float = 20.0    # after 20 min: close if any profit > 0
    stale_tier3_tp_pct: float = 0.0

    # --- Position timeout (hours) ---
    position_timeout_hours: float = 24.0

    # --- Scanner ---
    watchlist: list[str] = field(default_factory=lambda: [
        "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT",
        "AVAXUSDT", "LINKUSDT", "ADAUSDT", "MATICUSDT", "ARBUSDT",
    ])
    scanner_top_n: int = 5
    pinned_pairs: list[str] = field(default_factory=lambda: [
        "BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT",
    ])
    use_dynamic_watchlist: bool = True
    dynamic_watchlist_size: int = 15
    watchlist_min_turnover_usd: float = 10_000_000
    watchlist_max_spread_pct: float = 0.05
    funding_rate_max: float = 0.01   # testnet: 1 %
    funding_rate_max_demo_live: float = 0.001  # demo/live: 0.1 %

    @property
    def funding_rate_limit(self) -> float:
        return self.funding_rate_max_demo_live if self.mode in ("demo", "live") else self.funding_rate_max

    # --- Correlation filter ---
    use_correlation_filter: bool = True
    max_correlation: float = 0.85

    # --- Open Interest filter ---
    use_oi_filter: bool = True
    oi_interval: str = "1h"              # match trend timeframe (Bybit: 5min,15min,30min,1h,4h,1d)
    oi_change_skip: float = -0.02       # skip if OI dropped > 2%
    oi_change_bonus: float = 0.05       # strength bonus if OI rising
    oi_change_min_rise: float = 0.01    # min OI rise for bonus (1%)

    # --- Min strength (demo/live only) ---
    min_strength: float = 0.4

    # --- Session filter ---
    use_session_filter: bool = True
    quiet_hours_start: int = 0        # UTC
    quiet_hours_end: int = 6
    active_hours_start: int = 12
    active_hours_end: int = 20
    quiet_min_strength: float = 0.7
    active_min_strength: float = 0.35  # relaxed min_strength during active hours

    # --- 1M refinement (hybrid: 1H + 5M + 1M) ---
    use_1m_refinement: bool = True  # refine entry on 1m before opening

    # --- Scalping filters (orderbook, VWAP, spread) ---
    use_scalping_filters: bool = True
    tf_scalp: str = "1"
    orderbook_depth: int = 10
    orderbook_imbalance_min: float = 0.3
    vwap_max_deviation_pct: float = 1.0
    spread_max_pct: float = 0.05

    # --- Position re-evaluation (flip) ---
    use_position_flip: bool = True
    flip_min_hold_seconds: int = 600     # 10 min minimum before re-eval
    flip_min_loss_pct: float = 0.5       # only re-eval if loss > 0.5%
    flip_min_strength: float = 0.5       # new signal must be strong
    flip_max_per_symbol: int = 1         # max 1 flip per symbol per session
    flip_cooldown_seconds: int = 900     # 15 min cooldown after flip

    # --- Scheduling ---
    cycle_interval_seconds: int = 180  # 3 minutes

    # --- Logging ---
    log_dir: str = "logs"
    log_level: str = "DEBUG"

    # --- Strategy mode: "standard" or "aggressive" ---
    strategy_mode: str = "aggressive"

    # --- Aggressive scalping mode ---
    aggr_leverage: int = 5
    aggr_position_usd: float = 80.0
    aggr_max_positions: int = 3   # max total positions
    aggr_base_balance: float = 250.0      # reference balance for dynamic sizing
    aggr_target_daily_pct: float = 1.5    # realistic target 0.5–2%/day (for monitoring)
    aggr_max_position_pct: float = 0.25   # max position as % of balance
    aggr_position_per_symbol: dict[str, float] = field(default_factory=lambda: {
        "XAGUSDT": 60.0,  # silver — raised to offset fee drag vs small notionals
    })  # override aggr_position_usd per symbol (default = config value)
    aggr_pairs: list[str] = field(default_factory=lambda: [
        "BTCUSDT",      # crypto baseline (mutex with ETH)
        "ETHUSDT",      # eth — mutex with BTC
        "XAUTUSDT",     # gold — negative correlation to crypto (hedge)
        "NEARUSDT",     # independent high-vol altcoin
        "XAGUSDT",      # silver — commodity, low-corr with crypto
        "HYPEUSDT",     # low corr 0.37, high vol
    ])
    aggr_tp_pct: float = 1.0            # TP = 1.0% price move (~4% leveraged)
    aggr_sl_pct: float = 0.5            # SL = 0.5% price move (~2% leveraged)
    aggr_scan_interval: int = 12       # scan every 12s
    aggr_monitor_interval: int = 1      # monitor open positions every 1s
    aggr_max_hold_minutes: float = 9999  # effectively disabled — exits via TP/SL/BE/T1/T2/T3
    aggr_stale_tier1_minutes: float = 10   # tier 1: close if profit >= 75% of TP (was 5 for 1m)
    aggr_stale_tier1_tp_pct: float = 0.75
    aggr_stale_tier2_minutes: float = 15   # tier 2: close if profit >= 65% of TP (was 7)
    aggr_stale_tier2_tp_pct: float = 0.65
    aggr_stale_tier3_minutes: float = 20   # tier 3: min hold before any-profit exit
    aggr_stale_tier3_tp_pct: float = 0.0
    aggr_stale_tier3_min_pnl_pct: float = 0.15  # min unleveraged price move % (pnl_pct) for T3 exit

    # --- Near-TP stall detector (close when price stalls near TP then retreats) ---
    aggr_stall_close_enabled: bool = True
    aggr_stall_min_tp_captured: float = 0.9   # activate when peak PnL >= 90% of TP
    aggr_stall_drawdown_pct: float = 0.15     # close if PnL drops > 15% of TP dist from peak
    aggr_trail_be_atr_mult: float = 0.5   # move SL to BE when profit >= 0.5 x ATR (less early BE = fewer false exits)
    aggr_trail_be_minutes: float = 5      # or after 5 min in profit
    aggr_be_min_profit_pct: float = 0.12  # BE level = entry ± this % (buffer vs fees)
    aggr_trail_step_atr_mult: float = 0.3 # progressive trail: step SL by 0.3 x ATR per profit increase
    aggr_rsi_long_min: float = 40.0    # Buy allowed RSI 40-72
    aggr_rsi_long_max: float = 72.0   # block Buy when RSI > 72 (overbought)
    aggr_rsi_long_block_low: float = 48.0    # dead zone penalty: 48-58 → -10
    aggr_rsi_long_block_high: float = 58.0
    aggr_rsi_short_min: float = 28.0  # Sell allowed RSI 28-60
    aggr_rsi_short_max: float = 60.0  # block Sell when RSI > 60
    aggr_rsi_short_block_low: float = 42.0   # dead zone penalty: 42-52 → -10
    aggr_rsi_short_block_high: float = 52.0
    aggr_volume_ratio_min: float = 1.2   # volume > 1.2x SMA20
    aggr_momentum_candles: int = 3       # 2 of last 3 candles in direction
    aggr_consec_candle_block: int = 0     # disabled — was: block if 4+ consecutive candles in direction

    # --- 5M trend filter (fast-reacting, first to catch moves) ---
    aggr_5m_trend_enabled: bool = True
    aggr_5m_ema_fast: int = 5
    aggr_5m_ema_slow: int = 13
    aggr_5m_cache_seconds: int = 20      # cache for 20s (refreshes every scan)

    # --- Entry timeframe (5m = less noise than 1m, ATR/SL from same TF) ---
    aggr_entry_tf: str = "5"                  # entry + ATR on 5m (was 1m) — reduce fast SL
    aggr_require_both_trends: bool = True     # require 5m AND 15m aligned (was OR)
    # --- HTF trend filter (blocks counter-trend entries) ---
    aggr_htf_interval: str = "15"        # 15m candles for trend direction
    aggr_htf_ema_fast: int = 9
    aggr_htf_ema_slow: int = 21
    aggr_htf_cache_seconds: int = 60     # cache HTF trend for 60s

    # --- 1H trend filter (hourly direction, stronger filter) ---
    aggr_1h_trend_enabled: bool = True
    aggr_1h_cache_seconds: int = 120
    # 1H hard block: when True, blocks entry when 1H flat or against direction for symbols below
    aggr_1h_block_enabled: bool = False  # set True for legacy 1H-only hard block
    aggr_1h_block_symbols: list[str] = field(default_factory=lambda: [
        "BTCUSDT", "ETHUSDT", "XAUTUSDT", "NEARUSDT", "XAGUSDT", "HYPEUSDT",
    ])
    # Block only when BOTH 1H and 4H are against the trade (softer than aggr_1h_block_enabled)
    aggr_1h_4h_double_block_enabled: bool = True

    # --- 4H trend filter (penalty, not block) ---
    aggr_4h_trend_enabled: bool = True
    aggr_4h_cache_seconds: int = 300   # 5 min cache (4H candles rare)
    aggr_4h_against_penalty: int = 25  # score penalty when 4H against signal

    # --- 1D trend filter (penalty, not block) ---
    aggr_1d_trend_enabled: bool = True
    aggr_1d_cache_seconds: int = 600   # 10 min cache
    aggr_1d_against_penalty: int = 30  # score penalty when 1D against signal

    # --- Funding block thresholds (decimal: 0.01% = 0.0001) ---
    aggr_funding_block_long: float = 0.0001   # funding > this → block Sell
    aggr_funding_block_short: float = -0.0001  # funding < this → block Buy
    aggr_funding_enabled: bool = True

    # --- Impulse exhaustion filter (blocks late entries after extended moves) ---
    aggr_impulse_enabled: bool = True
    aggr_impulse_consec_candles: int = 3     # block if N+ consecutive 1H candles in signal direction
    aggr_impulse_1h_rsi_ob: float = 70.0     # block Buy when 1H RSI >= 70 (overbought)
    aggr_impulse_1h_rsi_os: float = 30.0     # block Sell when 1H RSI <= 30 (oversold)
    aggr_impulse_short_rsi_max: float = 50.0  # block Sell when 1H RSI > 50 (require bearish 1H for short)
    aggr_impulse_cache_seconds: int = 120    # cache duration (same as 1H trend)

    # --- Signal scoring system ---
    aggr_signal_min_score: int = 65       # legacy, overridden by aligned/adverse
    aggr_min_score_aligned: int = 92     # min score when 5m or 15m confirms direction
    aggr_min_score_adverse: int = 99     # effectively block adverse (5m/15m against)
    aggr_min_score_per_symbol: dict[str, dict[str, int]] = field(default_factory=lambda: {
        "BTCUSDT": {"Buy": 92, "Sell": 92},
        "ETHUSDT": {"Buy": 92, "Sell": 92},
        "XAUTUSDT": {"Buy": 92, "Sell": 90},
        "NEARUSDT": {"Buy": 92, "Sell": 92},
        "XAGUSDT": {"Buy": 92, "Sell": 92},
        "HYPEUSDT": {"Buy": 92, "Sell": 92},
    })
    aggr_adx_min: float = 25.0           # ADX above this = trending market (+10 score)
    aggr_sr_proximity_pct: float = 0.25  # skip entry if price within 0.25% of S/R (was 0.15 for 1m)
    # BTC/ETH: only one open at a time (first in wins, other waits until it closes)
    aggr_btc_eth_doge_mutex: list[str] = field(default_factory=lambda: ["BTCUSDT", "ETHUSDT"])
    aggr_xau_xag_mutex: list[str] = field(default_factory=lambda: ["XAUTUSDT", "XAGUSDT"])
    aggr_max_same_direction_buy: int = 2   # max Buy positions simultaneously
    aggr_max_same_direction_sell: int = 2  # max Sell positions
    aggr_pullback_proximity_pct: float = 0.45  # legacy, use ema_distance_* for gradation
    aggr_ema_distance_strong_pullback_pct: float = 0.2   # 0–0.2% → +15
    aggr_ema_distance_pullback_pct: float = 0.4         # 0.2–0.4% → +10
    aggr_vwap_proximity_pct: float = 0.4   # bonus if price near VWAP (was 0.2 for 1m, wider for 5m)
    aggr_max_ema_distance_pct: float = 0.65  # block entry if price too far from EMA (was 0.42 for 1m, wider for 5m)

    # --- ATR-based dynamic SL/TP (target RR ≈ 1.4: TP / SL = 2.8 / 2.0) ---
    aggr_sl_atr_mult: float = 2.0
    aggr_tp_atr_mult: float = 2.8
    aggr_sl_min_pct: float = 0.35
    aggr_sl_max_pct: float = 1.00        # clamp max SL distance (% of price)
    aggr_tp_min_pct: float = 0.4
    aggr_tp_max_pct: float = 1.20        # clamp max TP distance (% of price)
    aggr_tp_limit_order: bool = True  # TP as Limit (maker 0.02%) instead of Market (taker 0.055%)
    # SL as Stop-Limit for less liquid pairs (reduces slippage vs Stop-Market)
    aggr_sl_order_type_per_symbol: dict[str, str] = field(default_factory=lambda: {
        "BTCUSDT": "STOP_MARKET", "ETHUSDT": "STOP_MARKET", "XAUTUSDT": "STOP_MARKET",
        "NEARUSDT": "STOP_LIMIT", "XAGUSDT": "STOP_LIMIT", "HYPEUSDT": "STOP_LIMIT",
    })
    aggr_sl_limit_buffer_pct: float = 0.1  # for STOP_LIMIT: limit = sl ± 0.1%

    # --- Swing SL (SL behind N candle extremes instead of single ATR) ---
    aggr_swing_sl_enabled: bool = True
    aggr_swing_sl_candles: int = 4            # look back N candles on entry TF
    aggr_swing_sl_buffer_pct: float = 0.08    # extra buffer beyond swing extreme (%)

    # --- Whale / volume spike detection ---
    aggr_whale_enabled: bool = True
    aggr_whale_vol_block_mult: float = 4.0    # vol >= 4x SMA → block (manipulation/news)
    aggr_whale_vol_boost_mult: float = 1.5    # vol 1.5-2.5x SMA → score boost
    aggr_whale_vol_neutral_high: float = 2.5  # vol 2.5-4x → neutral (no block, no boost)
    aggr_whale_vol_boost_score: int = 15      # score bonus for riding whale momentum

    # --- Session filter (kill zones / quiet hours / hard block) ---
    aggr_session_filter_enabled: bool = True
    aggr_session_quiet_hours: list[tuple[int, int]] = field(default_factory=lambda: [(1, 6)])  # UTC 01-06 (MSK 04-09)
    aggr_session_quiet_score_penalty: int = 15   # raise effective min score by this in quiet hours
    aggr_session_kill_zones: list[tuple[int, int]] = field(default_factory=lambda: [(7, 8), (13, 15)])  # UTC: London 07-08, NY 13-15
    aggr_session_kill_zone_score_bonus: int = 5  # lower effective min score by this in kill zones
    # Hard block window: (hour, minute, hour, minute) — UTC, no entries at all
    aggr_session_block_windows: list[tuple[int, int, int, int]] = field(
        default_factory=lambda: [(1, 45, 7, 0)]  # UTC 01:45-07:00 = MSK 04:45-10:00 (fallback)
    )
    # Per-symbol session: overrides global block_windows and kill_zones when symbol in dict
    aggr_session_per_symbol: dict[str, dict] = field(default_factory=lambda: {
        "XAUTUSDT": {"hard_block": [(2, 0, 6, 0)], "kill": []},
        "XAGUSDT": {"hard_block": [(2, 0, 6, 0)], "kill": []},
        "BTCUSDT": {"hard_block": [(2, 0, 7, 0)], "kill": [(7, 8)]},
        "ETHUSDT": {"hard_block": [(2, 0, 7, 0)], "kill": [(7, 8)]},
        "NEARUSDT": {"hard_block": [(1, 45, 7, 0)], "kill": [(7, 8), (13, 15)]},
        "HYPEUSDT": {"hard_block": [(1, 45, 7, 0)], "kill": [(7, 8), (13, 15)]},
    })

    # --- ATR exhaustion filter (block entry on peak moves) ---
    aggr_atr_exhaustion_enabled: bool = True
    aggr_atr_exhaustion_mult: float = 2.0  # block if candle range > 2.0x ATR (was 1.6 for 1m, raised for 5m)
    aggr_atr_exhaustion_lookback: int = 3  # check last N candles

    # --- Market regime / chop filter ---
    aggr_chop_filter_enabled: bool = True
    aggr_chop_tf: str = "5"                   # chop detection on 5m (was 1m) — less noise
    aggr_chop_skip_symbols: list[str] = field(default_factory=lambda: ["XAUTUSDT"])  # gold often range-bound

    # --- Spread/liquidity check (per-symbol max spread %) ---
    aggr_max_spread_pct: dict[str, float] = field(default_factory=lambda: {
        "BTCUSDT": 0.03, "ETHUSDT": 0.04, "XAUTUSDT": 0.05,
        "NEARUSDT": 0.08, "XAGUSDT": 0.10, "HYPEUSDT": 0.12,
    })

    # --- Score spike filter (ignore sharp score changes — possible wick/flash) ---
    aggr_score_spike_delta: int = 35      # skip entry if |Δscore| > this in one scan
    aggr_score_spike_window_sec: int = 120  # only check if prev score within this window (was 45, < scan 60s)

    # --- Circuit breaker (pause after SL cascade, escalating) ---
    aggr_cb_sl_count: int = 2             # N stop-losses within window triggers pause
    aggr_cb_window_sec: int = 300         # 5 min window
    aggr_cb_pause_sec: int = 600          # base pause (10 min), escalates x1.5 each trigger
    aggr_cb_max_pause_sec: int = 600      # max pause 10 min
    aggr_cb_escalation_mult: float = 1.5  # multiplier for each consecutive trigger

    # --- Per-symbol cooldown after SL ---
    aggr_symbol_cooldown_sec: int = 120   # 2 min cooldown on symbol after SL

    # --- Daily loss limit (hard stop) ---
    aggr_max_consecutive_losses: int = 3  # after N consecutive losses -> extended pause
    aggr_consecutive_loss_pause_sec: int = 1800  # 30 min hard stop after streak
    # --- Drawdown circuit breaker ---
    aggr_daily_drawdown_limit_pct: float = 3.0   # stop trading for the day
    aggr_session_loss_limit_pct: float = 2.0     # stop for session window
    aggr_session_window_hours: float = 4.0       # session = last N hours

    # --- Momentum spike filter (block entry if price surging against signal) ---
    aggr_momentum_surge_pct: float = 0.5   # if price moved >0.5% against signal, block (was 0.22 for 1m)
    aggr_momentum_surge_candles: int = 3   # look-back candles (was 5; on 5m = 15 min)

    # --- Strong last candle filter (avoid chasing at peak) ---
    aggr_strong_candle_filter_enabled: bool = True
    aggr_strong_candle_body_ratio: float = 0.85  # block if last candle body/range > this (was 0.76 for 1m, higher for 5m)

    # --- Web dashboard ---
    web_dashboard_enabled: bool = True
    web_dashboard_port: int = 8765

    # --- Derived helpers ---
    @property
    def category(self) -> str:
        return "linear"


cfg = TradingConfig()
