from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from bybit_bot.config import cfg

_INITIALIZED = False


def setup_logging() -> logging.Logger:
    global _INITIALIZED
    if _INITIALIZED:
        return logging.getLogger("bybit_bot")

    log_dir = Path(cfg.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("bybit_bot")
    logger.setLevel(getattr(logging, cfg.log_level.upper(), logging.INFO))

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_dir / "bot.log",
        maxBytes=5 * 1024 * 1024,  # 5 MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    trade_handler = RotatingFileHandler(
        log_dir / "trades.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=10,
        encoding="utf-8",
    )
    trade_handler.setFormatter(fmt)
    trade_logger = logging.getLogger("bybit_bot.trades")
    trade_logger.addHandler(trade_handler)

    import io
    utf8_stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    console_handler = logging.StreamHandler(utf8_stdout)
    console_handler.setFormatter(fmt)
    console_handler.setLevel(logging.INFO)  # console: INFO only, no DEBUG spam
    logger.addHandler(console_handler)

    _INITIALIZED = True
    return logger


def get_logger(name: str = "bybit_bot") -> logging.Logger:
    if not _INITIALIZED:
        setup_logging()
    return logging.getLogger(name)
