"""Economic events filter — block trading around high-impact news.

Load events from bybit_bot/data/economic_events.json.
Format: [{"datetime_utc": "2025-03-17T14:30", "type": "FOMC", "block_symbols": ["XAUTUSDT", "XAGUSDT", "BTCUSDT"]}]
Block window: 15 min before to 30 min after event (UTC).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

_EVENTS_PATH = Path(__file__).resolve().parent / "data" / "economic_events.json"
_BEFORE_MIN = 15
_AFTER_MIN = 30


def _load_events() -> list[dict]:
    """Load events from JSON file."""
    if not _EVENTS_PATH.exists():
        return []
    try:
        with open(_EVENTS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def is_event_blocking(symbol: str, utc_now: datetime | None = None) -> bool:
    """Return True if symbol is blocked by an economic event within the window.

    Window: 15 min before to 30 min after event (UTC).
    """
    now = utc_now or datetime.now(timezone.utc)
    now_ts = now.timestamp()

    for ev in _load_events():
        block_symbols = ev.get("block_symbols", [])
        if symbol not in block_symbols:
            continue
        dt_str = ev.get("datetime_utc", "")
        if not dt_str:
            continue
        try:
            # Parse ISO format: 2025-03-17T14:30 or 2025-03-17T14:30:00
            if "T" in dt_str:
                ev_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            else:
                ev_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=timezone.utc)
            ev_ts = ev_dt.timestamp()
            window_start = ev_ts - _BEFORE_MIN * 60
            window_end = ev_ts + _AFTER_MIN * 60
            if window_start <= now_ts <= window_end:
                return True
        except (ValueError, TypeError):
            continue
    return False
