"""Web dashboard server — FastAPI + WebSocket.

Runs in a daemon thread inside the bot process.
Shares state via the singleton ``hub`` object.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from bybit_bot.config import cfg

log = logging.getLogger(__name__)

DIST_DIR = Path(__file__).resolve().parent.parent / "dashboard" / "dist"


# ---------------------------------------------------------------------------
# Shared state hub (written by bot, read by API)
# ---------------------------------------------------------------------------
@dataclass
class DashboardHub:
    balance: float = 0.0
    positions: list[dict] = field(default_factory=list)
    pairs_monitor: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    cb_per_symbol: dict = field(default_factory=dict)
    bot_running: bool = False
    mode: str = ""
    leverage: int = 0
    position_usd: float = 0.0
    max_positions: int = 0
    max_buy: int = 2
    max_sell: int = 2
    total_pnl: float = 0.0
    log_lines: deque = field(default_factory=lambda: deque(maxlen=300))
    _version: int = 0
    last_scan_ts: float = 0.0
    last_monitor_ts: float = 0.0
    force_close_request: str | None = None  # set by UI, consumed by bot

    def update(
        self,
        balance: float,
        positions: list[dict],
        pairs_monitor: list[dict],
        stats: dict,
        cb_per_symbol: dict | None = None,
        total_pnl: float = 0.0,
        last_scan_ts: float = 0.0,
        last_monitor_ts: float = 0.0,
    ) -> None:
        self.balance = balance
        self.positions = positions
        self.pairs_monitor = pairs_monitor
        self.stats = stats
        self.cb_per_symbol = cb_per_symbol or {}
        self.total_pnl = total_pnl
        self.mode = cfg.mode.upper()
        self.leverage = cfg.aggr_leverage
        self.position_usd = cfg.aggr_position_usd
        self.max_positions = cfg.aggr_max_positions
        self.max_buy = cfg.aggr_max_same_direction_buy
        self.max_sell = cfg.aggr_max_same_direction_sell
        if last_scan_ts > 0:
            self.last_scan_ts = last_scan_ts
        if last_monitor_ts > 0:
            self.last_monitor_ts = last_monitor_ts
        self._version += 1

    def update_positions(
        self,
        positions: list[dict],
        total_pnl: float = 0.0,
        mark_prices: dict[str, float] | None = None,
    ) -> None:
        self.positions = positions
        self.total_pnl = total_pnl
        open_symbols = {p.get("symbol") for p in positions}
        for pm in self.pairs_monitor:
            pm["inPosition"] = pm.get("symbol") in open_symbols
            if mark_prices:
                sym = pm.get("symbol")
                if sym and sym in mark_prices:
                    pm["price"] = mark_prices[sym]
        self._version += 1

    def snapshot(self) -> dict[str, Any]:
        import time as _t
        now = _t.time()
        return {
            "balance": self.balance,
            "positions": self.positions,
            "pairsMonitor": self.pairs_monitor,
            "stats": self.stats,
            "cbPerSymbol": self.cb_per_symbol,
            "botRunning": self.bot_running,
            "mode": self.mode,
            "leverage": self.leverage,
            "positionUsd": self.position_usd,
            "maxPositions": self.max_positions,
            "maxBuy": self.max_buy,
            "maxSell": self.max_sell,
            "totalPnl": round(self.total_pnl, 4),
            "logLines": list(self.log_lines),
            "version": self._version,
            "scanInterval": cfg.aggr_scan_interval,
            "monitorInterval": cfg.aggr_monitor_interval,
            "cbPauseSec": cfg.aggr_cb_pause_sec,
            "serverNow": round(now, 3),
            "lastScanTs": round(self.last_scan_ts, 3),
            "lastMonitorTs": round(self.last_monitor_ts, 3),
        }


hub = DashboardHub()


# ---------------------------------------------------------------------------
# Log handler — captures log lines into the hub
# ---------------------------------------------------------------------------
class WebLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            hub.log_lines.append(msg)
        except Exception:
            pass


def install_log_handler() -> None:
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                            datefmt="%Y-%m-%d %H:%M:%S")
    handler = WebLogHandler()
    handler.setFormatter(fmt)
    handler.setLevel(logging.INFO)
    logging.getLogger().addHandler(handler)


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------
app = FastAPI(title="AI PROX Dashboard")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_ws_clients: set[WebSocket] = set()
_bot_stop_callback = None
_bot_start_callback = None


def set_bot_callbacks(start_fn, stop_fn):
    global _bot_start_callback, _bot_stop_callback
    _bot_start_callback = start_fn
    _bot_stop_callback = stop_fn


@app.get("/api/state")
async def get_state():
    return JSONResponse(hub.snapshot())


@app.post("/api/stop")
async def stop_bot():
    if _bot_stop_callback:
        _bot_stop_callback()
        return {"status": "stopping"}
    return {"status": "no callback"}


@app.post("/api/start")
async def start_bot():
    if _bot_start_callback:
        _bot_start_callback()
        return {"status": "starting"}
    return {"status": "no callback"}


@app.get("/api/settings")
async def get_settings():
    return JSONResponse({
        "leverage": cfg.aggr_leverage,
        "positionUsd": cfg.aggr_position_usd,
        "maxBuy": cfg.aggr_max_same_direction_buy,
        "maxSell": cfg.aggr_max_same_direction_sell,
        "maxPositions": cfg.aggr_max_positions,
        "h1TrendEnabled": cfg.aggr_1h_trend_enabled,
        "scanInterval": cfg.aggr_scan_interval,
        "monitorInterval": cfg.aggr_monitor_interval,
        "cbPauseSec": cfg.aggr_cb_pause_sec,
    })


@app.post("/api/settings")
async def post_settings(body: dict = Body(default={})):
    leverage = body.get("leverage")
    if leverage is not None:
        v = int(leverage)
        if 1 <= v <= 20:
            cfg.aggr_leverage = v
    position_usd = body.get("positionUsd")
    if position_usd is not None:
        v = float(position_usd)
        if v > 0:
            cfg.aggr_position_usd = v
    max_buy = body.get("maxBuy")
    if max_buy is not None:
        v = int(max_buy)
        if 1 <= v <= 3:
            cfg.aggr_max_same_direction_buy = v
    max_sell = body.get("maxSell")
    if max_sell is not None:
        v = int(max_sell)
        if 1 <= v <= 3:
            cfg.aggr_max_same_direction_sell = v
    scan_int = body.get("scanInterval")
    if scan_int is not None:
        v = int(scan_int)
        if 5 <= v <= 120:
            cfg.aggr_scan_interval = v
    mon_int = body.get("monitorInterval")
    if mon_int is not None:
        v = int(mon_int)
        if 1 <= v <= 30:
            cfg.aggr_monitor_interval = v
    cb_pause = body.get("cbPauseSec")
    if cb_pause is not None:
        v = int(cb_pause)
        if 10 <= v <= 3600:
            cfg.aggr_cb_pause_sec = v
    hub.max_buy = cfg.aggr_max_same_direction_buy
    hub.max_sell = cfg.aggr_max_same_direction_sell
    hub.leverage = cfg.aggr_leverage
    hub.position_usd = cfg.aggr_position_usd
    hub._version += 1
    return JSONResponse({"status": "ok"})


@app.get("/api/winrate-history")
async def get_winrate_history(period: str = Query("day")):
    from bybit_bot.trade_journal import get_winrate_history as _get_wr
    if period not in ("day", "week", "month"):
        period = "day"
    data = _get_wr(period)
    return JSONResponse(data)


@app.get("/api/pnl-history")
async def get_pnl_history(period: str = Query("day")):
    from bybit_bot.trade_journal import get_pnl_history as _get_pnl
    if period not in ("day", "week", "month"):
        period = "day"
    data = _get_pnl(period)
    return JSONResponse(data)


def _sync_position_from_exchange(symbol: str) -> None:
    """Fetch position for symbol from Bybit and update hub.positions."""
    from bybit_bot.market_data import get_session
    from bybit_bot.config import cfg

    session = get_session()
    try:
        resp = session.get_positions(category=cfg.category, symbol=symbol)
        items = resp["result"]["list"]
        pos_data = None
        for p in items:
            if float(p.get("size", 0)) > 0:
                pos_data = p
                break

        current = list(hub.positions)
        current = [p for p in current if p.get("symbol") != symbol]

        if pos_data:
            entry = float(pos_data.get("avgPrice") or 0)
            mark = float(pos_data.get("markPrice") or pos_data.get("lastPrice") or entry)
            qty = float(pos_data.get("size", 0))
            side = pos_data.get("side", "Buy")
            created = float(pos_data.get("createdTime", 0)) / 1000
            held_min = (time.time() - created) / 60 if created > 0 else 0

            if side == "Buy":
                pnl_pct = (mark - entry) / entry * 100 * cfg.aggr_leverage
                pnl_usd = (mark - entry) * qty
            else:
                pnl_pct = (entry - mark) / entry * 100 * cfg.aggr_leverage
                pnl_usd = (entry - mark) * qty

            sl = float(pos_data.get("stopLoss") or 0)
            tp = float(pos_data.get("takeProfit") or 0)
            sl_pct = abs(sl - entry) / entry * 100 if sl > 0 else 0
            tp_pct = abs(tp - entry) / entry * 100 if tp > 0 else 0

            from bybit_bot.config import cfg
            exit_rate = 0.0002 if cfg.aggr_tp_limit_order else 0.00055
            fee_usd = entry * qty * (0.00055 + exit_rate)
            # bePnlUsd only when BE is set (from bot); sync has no breakeven info
            current.append({
                "symbol": symbol,
                "side": side,
                "qty": qty,
                "entryPrice": entry,
                "markPrice": mark,
                "pnlPct": round(pnl_pct, 2),
                "pnlUsd": round(pnl_usd, 4),
                "heldMin": round(held_min, 1),
                "slPct": round(sl_pct, 2),
                "tpPct": round(tp_pct, 2),
                "breakeven": False,
                "totalFeeUsd": round(fee_usd, 4),
                "bePnlUsd": None,
            })

        hub.positions = current
        total_pnl = sum(p.get("pnlUsd", 0) for p in current)
        hub.total_pnl = total_pnl

        for pm in hub.pairs_monitor:
            if pm.get("symbol") == symbol:
                pm["inPosition"] = symbol in [p.get("symbol") for p in current]
                break
    except Exception as e:
        log.warning("Sync position %s failed: %s", symbol, e)


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    _ws_clients.add(websocket)
    last_version = -1
    try:
        while True:
            if hub._version != last_version:
                last_version = hub._version
                await websocket.send_json(hub.snapshot())
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                msg = json.loads(data)
                action = msg.get("action")
                if action == "stop" and _bot_stop_callback:
                    _bot_stop_callback()
                elif action == "start" and _bot_start_callback:
                    _bot_start_callback()
                elif action == "force_close":
                    sym = msg.get("symbol")
                    if sym:
                        hub.force_close_request = sym
                        hub._version += 1
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _ws_clients.discard(websocket)


if DIST_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST_DIR / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        file = DIST_DIR / full_path
        if file.is_file():
            return FileResponse(str(file))
        return FileResponse(str(DIST_DIR / "index.html"))


# ---------------------------------------------------------------------------
# Server thread
# ---------------------------------------------------------------------------
_server_thread: threading.Thread | None = None


def start_server(port: int | None = None) -> None:
    global _server_thread
    if _server_thread and _server_thread.is_alive():
        return

    port = port or cfg.web_dashboard_port
    install_log_handler()

    import uvicorn

    def _run():
        uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning")

    _server_thread = threading.Thread(target=_run, daemon=True, name="web-dashboard")
    _server_thread.start()
    log.info("Web dashboard started on http://localhost:%d", port)
