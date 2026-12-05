from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger

log = get_logger(__name__)

DB_PATH = Path(cfg.log_dir) / "trades.db"


@dataclass
class TradeStats:
    total: int
    wins: int
    losses: int
    win_rate: float
    avg_pnl_pct: float
    total_pnl_usd: float
    gross_profit_usd: float
    gross_loss_usd: float
    profit_factor: float
    avg_hold_seconds: float


def _get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol          TEXT NOT NULL,
            side            TEXT NOT NULL,
            entry_price     REAL NOT NULL,
            exit_price      REAL DEFAULT 0,
            qty             REAL NOT NULL,
            pnl_usd         REAL DEFAULT 0,
            pnl_pct         REAL DEFAULT 0,
            entry_time      REAL NOT NULL,
            exit_time       REAL DEFAULT 0,
            hold_seconds    REAL DEFAULT 0,
            signal_strength REAL DEFAULT 0,
            rsi_at_entry    REAL DEFAULT 0,
            atr_at_entry    REAL DEFAULT 0,
            trend_direction TEXT DEFAULT '',
            closed_by       TEXT DEFAULT '',
            status          TEXT DEFAULT 'open'
        )
    """)
    conn.commit()


_conn: Optional[sqlite3.Connection] = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = _get_conn()
        _ensure_table(_conn)
    return _conn


def record_open(
    symbol: str,
    side: str,
    entry_price: float,
    qty: float,
    signal_strength: float = 0.0,
    rsi_at_entry: float = 0.0,
    atr_at_entry: float = 0.0,
    trend_direction: str = "",
) -> int:
    conn = _db()
    cur = conn.execute(
        """INSERT INTO trades
           (symbol, side, entry_price, qty, entry_time,
            signal_strength, rsi_at_entry, atr_at_entry, trend_direction, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')""",
        (symbol, side, entry_price, qty, time.time(),
         signal_strength, rsi_at_entry, atr_at_entry, trend_direction),
    )
    conn.commit()
    trade_id = cur.lastrowid
    log.debug("Journal: recorded open #%d %s %s", trade_id, side, symbol)
    return trade_id


def record_close(
    symbol: str,
    side: str,
    exit_price: float,
    pnl_usd: float,
    pnl_pct: float,
    closed_by: str = "",
    journal_id: int = 0,
) -> None:
    conn = _db()
    now = time.time()

    if journal_id > 0:
        row = conn.execute(
            "SELECT id, entry_time, status FROM trades WHERE id=?", (journal_id,)
        ).fetchone()
        if row is None or row["status"] == "closed":
            log.debug("Journal: trade #%d already closed or missing — skip", journal_id)
            return
    else:
        row = conn.execute(
            "SELECT id, entry_time FROM trades WHERE symbol=? AND side=? AND status='open' "
            "ORDER BY id DESC LIMIT 1",
            (symbol, side),
        ).fetchone()

    if row is None:
        log.debug("Journal: no open trade found for %s %s — skip", side, symbol)
        return

    hold = now - row["entry_time"]
    conn.execute(
        """UPDATE trades SET exit_price=?, pnl_usd=?, pnl_pct=?,
           exit_time=?, hold_seconds=?, closed_by=?, status='closed'
           WHERE id=? AND status='open'""",
        (exit_price, pnl_usd, pnl_pct, now, hold, closed_by, row["id"]),
    )
    conn.commit()
    log.debug("Journal: recorded close #%d %s %s PnL=%.4f USD", row["id"], side, symbol, pnl_usd)


def _aggr_where(trend_filter: str) -> tuple[str, tuple]:
    """For trend_filter='aggr' include aggr_sync, aggr_resync. Returns (trend_sql, params)."""
    if trend_filter == "aggr":
        return "trend_direction LIKE 'aggr%'", ()
    return "trend_direction=?", (trend_filter,)


def get_stats(trend_filter: str | None = None) -> TradeStats:
    """Get trade statistics. If trend_filter='aggr', only count aggressive scalping trades."""
    conn = _db()
    if trend_filter:
        trend_sql, trend_params = _aggr_where(trend_filter)
        rows = conn.execute(
            f"SELECT pnl_usd, pnl_pct, hold_seconds FROM trades WHERE status='closed' AND {trend_sql}",
            trend_params,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT pnl_usd, pnl_pct, hold_seconds FROM trades WHERE status='closed'"
        ).fetchall()

    if not rows:
        return TradeStats(0, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    total = len(rows)
    wins = sum(1 for r in rows if r["pnl_usd"] >= 0)
    losses = total - wins
    win_rate = wins / total if total > 0 else 0.0
    avg_pnl = sum(r["pnl_pct"] for r in rows) / total
    total_pnl = sum(r["pnl_usd"] for r in rows)
    avg_hold = sum(r["hold_seconds"] for r in rows) / total

    gross_profit = sum(r["pnl_usd"] for r in rows if r["pnl_usd"] > 0)
    gross_loss = abs(sum(r["pnl_usd"] for r in rows if r["pnl_usd"] < 0))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

    return TradeStats(
        total=total,
        wins=wins,
        losses=losses,
        win_rate=round(win_rate, 3),
        avg_pnl_pct=round(avg_pnl, 2),
        total_pnl_usd=round(total_pnl, 2),
        gross_profit_usd=round(gross_profit, 2),
        gross_loss_usd=round(gross_loss, 2),
        profit_factor=round(profit_factor, 2),
        avg_hold_seconds=round(avg_hold, 0),
    )


def get_pnl_since(trend_filter: str | None, since_timestamp: float) -> float:
    """Sum of pnl_usd for closed trades with exit_time >= since_timestamp."""
    conn = _db()
    if trend_filter:
        trend_sql, trend_params = _aggr_where(trend_filter)
        row = conn.execute(
            f"SELECT COALESCE(SUM(pnl_usd), 0) as total FROM trades "
            f"WHERE status='closed' AND {trend_sql} AND exit_time >= ?",
            (*trend_params, since_timestamp),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COALESCE(SUM(pnl_usd), 0) as total FROM trades "
            "WHERE status='closed' AND exit_time >= ?",
            (since_timestamp,),
        ).fetchone()
    return float(row["total"]) if row else 0.0


def get_trades_last_hour(trend_filter: str | None = None) -> int:
    """Count closed trades in the last 60 minutes."""
    import time as _time
    conn = _db()
    cutoff = _time.time() - 3600
    if trend_filter:
        trend_sql, trend_params = _aggr_where(trend_filter)
        row = conn.execute(
            f"SELECT COUNT(*) as cnt FROM trades WHERE {trend_sql} AND exit_time >= ?",
            (*trend_params, cutoff),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM trades WHERE status='closed' AND exit_time >= ?",
            (cutoff,),
        ).fetchone()
    return row["cnt"] if row else 0


def get_trades_by_symbol(trend_filter: str | None = None) -> dict[str, int]:
    """Return {symbol: count} for closed trades, optionally filtered by trend_direction."""
    conn = _db()
    if trend_filter:
        trend_sql, trend_params = _aggr_where(trend_filter)
        rows = conn.execute(
            f"SELECT symbol, COUNT(*) as cnt FROM trades WHERE status='closed' AND {trend_sql} GROUP BY symbol",
            trend_params,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT symbol, COUNT(*) as cnt FROM trades "
            "WHERE status='closed' GROUP BY symbol"
        ).fetchall()
    return {r["symbol"]: r["cnt"] for r in rows}


def get_trades_wl_by_symbol(trend_filter: str | None = None) -> dict[str, dict[str, int]]:
    """Return {symbol: {wins, losses}} for closed trades."""
    conn = _db()
    if trend_filter:
        trend_sql, trend_params = _aggr_where(trend_filter)
        rows = conn.execute(
            f"SELECT symbol, "
            f"SUM(CASE WHEN pnl_usd >= 0 THEN 1 ELSE 0 END) as wins, "
            f"SUM(CASE WHEN pnl_usd < 0 THEN 1 ELSE 0 END) as losses "
            f"FROM trades WHERE status='closed' AND {trend_sql} GROUP BY symbol",
            trend_params,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT symbol, "
            "SUM(CASE WHEN pnl_usd >= 0 THEN 1 ELSE 0 END) as wins, "
            "SUM(CASE WHEN pnl_usd < 0 THEN 1 ELSE 0 END) as losses "
            "FROM trades WHERE status='closed' GROUP BY symbol"
        ).fetchall()
    return {r["symbol"]: {"wins": r["wins"], "losses": r["losses"]} for r in rows}


def get_pair_winrate(symbol: str) -> float:
    conn = _db()
    rows = conn.execute(
        "SELECT pnl_usd FROM trades WHERE symbol=? AND status='closed'",
        (symbol,),
    ).fetchall()
    if not rows:
        return 0.5
    wins = sum(1 for r in rows if r["pnl_usd"] >= 0)
    return wins / len(rows)


def get_winrate_history(period: str = "day") -> list[dict]:
    """Aggregate win rate by time buckets for charting.
    period: 'day' (24h by hour), 'week' (7d by day), 'month' (30d by day)
    Returns list of {timestamp, winRate, total, wins, losses, pnl}
    Uses its own connection (API may run in a different thread than the bot).
    """
    import time as _time
    conn = _get_conn()
    now = _time.time()

    if period == "day":
        window_sec = 24 * 3600
        bucket_sec = 3600  # 1 hour
    elif period == "week":
        window_sec = 7 * 86400
        bucket_sec = 86400  # 1 day
    elif period == "month":
        window_sec = 30 * 86400
        bucket_sec = 86400  # 1 day
    else:
        period = "day"
        window_sec = 24 * 3600
        bucket_sec = 3600

    cutoff = now - window_sec
    try:
        rows = conn.execute(
            """SELECT exit_time, pnl_usd FROM trades
               WHERE status='closed' AND exit_time >= ? AND trend_direction LIKE 'aggr%'
               ORDER BY exit_time ASC""",
            (cutoff,),
        ).fetchall()
    finally:
        conn.close()

    # Build buckets
    buckets: dict[int, list[tuple[float, float]]] = {}
    for r in rows:
        ts = r["exit_time"]
        bucket = int(ts // bucket_sec) * bucket_sec
        if bucket not in buckets:
            buckets[bucket] = []
        buckets[bucket].append((ts, r["pnl_usd"]))

    # Ensure all buckets in range exist (fill gaps with empty)
    start_bucket = int(cutoff // bucket_sec) * bucket_sec
    end_bucket = int(now // bucket_sec) * bucket_sec
    result = []
    b = start_bucket
    while b <= end_bucket:
        items = buckets.get(b, [])
        total = len(items)
        if total > 0:
            wins = sum(1 for _, pnl in items if pnl >= 0)
            losses = total - wins
            pnl_sum = sum(pnl for _, pnl in items)
            wr = wins / total * 100
            result.append({
                "timestamp": b,
                "winRate": round(wr, 1),
                "total": total,
                "wins": wins,
                "losses": losses,
                "pnl": round(pnl_sum, 2),
            })
        b += bucket_sec

    return result


def get_pnl_history(period: str = "day") -> list[dict]:
    """Cumulative PnL by time buckets for charting.
    period: 'day' (24h by hour), 'week' (7d by day), 'month' (30d by day)
    Returns list of {timestamp, cumulativePnl, total, pnl} — cumulativePnl is running sum.
    Uses its own connection (API may run in a different thread than the bot).
    Includes aggr + legacy (trend_direction NULL/empty) trades for full PnL picture.
    """
    import time as _time
    conn = _get_conn()
    now = _time.time()

    if period == "day":
        window_sec = 24 * 3600
        bucket_sec = 3600  # 1 hour
    elif period == "week":
        window_sec = 7 * 86400
        bucket_sec = 86400  # 1 day
    elif period == "month":
        window_sec = 30 * 86400
        bucket_sec = 86400  # 1 day
    else:
        period = "day"
        window_sec = 24 * 3600
        bucket_sec = 3600

    cutoff = now - window_sec
    try:
        rows = conn.execute(
            """SELECT exit_time, pnl_usd FROM trades
               WHERE status='closed' AND exit_time >= ?
               AND (trend_direction LIKE 'aggr%' OR trend_direction IS NULL OR trend_direction = '')
               ORDER BY exit_time ASC""",
            (cutoff,),
        ).fetchall()
    finally:
        conn.close()

    # Build buckets
    buckets: dict[int, list[float]] = {}
    for r in rows:
        ts = r["exit_time"]
        bucket = int(ts // bucket_sec) * bucket_sec
        if bucket not in buckets:
            buckets[bucket] = []
        buckets[bucket].append(r["pnl_usd"])

    # Ensure all buckets in range exist, compute cumulative
    start_bucket = int(cutoff // bucket_sec) * bucket_sec
    end_bucket = int(now // bucket_sec) * bucket_sec
    result = []
    cumulative = 0.0
    b = start_bucket
    while b <= end_bucket:
        items = buckets.get(b, [])
        total = len(items)
        pnl_sum = sum(items)
        cumulative += pnl_sum
        result.append({
            "timestamp": b,
            "cumulativePnl": round(cumulative, 2),
            "total": total,
            "pnl": round(pnl_sum, 2),
        })
        b += bucket_sec

    return result


def get_worst_pairs(min_trades: int = 3, max_winrate: float = 0.3) -> list[str]:
    conn = _db()
    rows = conn.execute(
        """SELECT symbol, COUNT(*) as cnt,
                  SUM(CASE WHEN pnl_usd >= 0 THEN 1 ELSE 0 END) as wins
           FROM trades WHERE status='closed'
           GROUP BY symbol HAVING cnt >= ?""",
        (min_trades,),
    ).fetchall()
    return [r["symbol"] for r in rows if r["wins"] / r["cnt"] < max_winrate]
