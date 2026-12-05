from __future__ import annotations

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger

log = get_logger(__name__)


def can_open_position(current_count: int) -> bool:
    if current_count >= cfg.max_positions:
        log.info("Max positions reached (%d/%d)", current_count, cfg.max_positions)
        return False
    return True


def check_total_exposure(used_margin: float, balance: float) -> bool:
    if balance <= 0:
        return False
    ratio = used_margin / balance
    if ratio >= cfg.max_exposure_pct:
        log.info(
            "Exposure limit: used_margin=%.2f, balance=%.2f, ratio=%.1f%% >= %.0f%%",
            used_margin, balance, ratio * 100, cfg.max_exposure_pct * 100,
        )
        return False
    return True


def calculate_position_size(
    balance: float,
    entry_price: float,
    sl_price: float,
    symbol: str = "",
) -> float:
    risk_amount = balance * cfg.position_size_pct
    sl_distance_pct = abs(entry_price - sl_price) / entry_price
    if sl_distance_pct <= 0:
        log.warning("Invalid SL distance, returning 0 qty")
        return 0.0

    # margin needed so that SL hit loses exactly risk_amount
    # loss = qty * |entry - sl|
    # margin = qty * entry / leverage
    # We want: qty * |entry - sl| = risk_amount
    qty = risk_amount / abs(entry_price - sl_price)

    margin_needed = qty * entry_price / cfg.leverage
    max_margin = balance * cfg.position_size_pct
    if cfg.max_position_usd > 0:
        max_margin = min(max_margin, cfg.max_position_usd)
    if margin_needed > max_margin:
        qty = max_margin * cfg.leverage / entry_price
        margin_needed = max_margin

    log.debug(
        "Risk calc %s: qty=%.6f risk=$%.2f margin=$%.2f sl_dist=%.2f%%",
        symbol or "N/A", qty, risk_amount, margin_needed, sl_distance_pct * 100,
    )
    return qty


def calculate_sl(entry: float, atr: float, side: str) -> float:
    distance = atr * cfg.sl_atr_multiplier
    if side == "Buy":
        return entry - distance
    return entry + distance


def calculate_tp(entry: float, sl_price: float, ratio: float = cfg.tp_rr_ratio) -> float:
    sl_distance = abs(entry - sl_price)
    if entry > sl_price:  # long
        return entry + sl_distance * ratio
    return entry - sl_distance * ratio


def round_qty(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    return round(qty - (qty % step), 10)


def round_price(price: float, tick: float) -> float:
    if tick <= 0:
        return price
    return round(round(price / tick) * tick, 10)
