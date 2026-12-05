from __future__ import annotations

import threading
from typing import Callable, Optional

from pybit.unified_trading import WebSocket

from bybit_bot.config import cfg
from bybit_bot.logger import get_logger

log = get_logger(__name__)


class WsClient:
    """Manages public (market data) and private (account) WebSocket streams."""

    def __init__(self):
        self._ws_public: Optional[WebSocket] = None
        self._ws_private: Optional[WebSocket] = None
        self._lock = threading.Lock()
        self._position_callbacks: list[Callable] = []
        self._order_callbacks: list[Callable] = []
        self._wallet_callbacks: list[Callable] = []
        self._kline_callbacks: dict[str, Callable] = {}

    def _ws_kwargs(self, channel_type: str, private: bool = False) -> dict:
        kwargs: dict = {
            "channel_type": channel_type,
            "testnet": cfg.testnet,
            "demo": cfg.is_demo,
        }
        if private:
            kwargs["api_key"] = cfg.api_key
            kwargs["api_secret"] = cfg.api_secret
        return kwargs

    def connect_public(self) -> None:
        with self._lock:
            if self._ws_public is not None:
                return
            self._ws_public = WebSocket(**self._ws_kwargs("linear"))
            log.info("Public WebSocket connected (mode=%s)", cfg.mode)

    def connect_private(self) -> None:
        with self._lock:
            if self._ws_private is not None:
                return
            self._ws_private = WebSocket(**self._ws_kwargs("private", private=True))
            log.info("Private WebSocket connected (mode=%s)", cfg.mode)

    def subscribe_kline(self, symbol: str, interval: str, callback: Callable) -> None:
        if self._ws_public is None:
            self.connect_public()

        key = f"{symbol}_{interval}"
        self._kline_callbacks[key] = callback

        def _handle(msg):
            try:
                callback(msg)
            except Exception as e:
                log.error("Kline callback error (%s): %s", key, e)

        self._ws_public.kline_stream(int(interval), symbol, _handle)
        log.info("Subscribed to kline: %s %sm", symbol, interval)

    def subscribe_positions(self, callback: Callable) -> None:
        if self._ws_private is None:
            self.connect_private()
        self._position_callbacks.append(callback)

        def _handle(msg):
            try:
                callback(msg)
            except Exception as e:
                log.error("Position callback error: %s", e)

        self._ws_private.position_stream(_handle)
        log.info("Subscribed to position stream")

    def subscribe_orders(self, callback: Callable) -> None:
        if self._ws_private is None:
            self.connect_private()
        self._order_callbacks.append(callback)

        def _handle(msg):
            try:
                callback(msg)
            except Exception as e:
                log.error("Order callback error: %s", e)

        self._ws_private.order_stream(_handle)
        log.info("Subscribed to order stream")

    def subscribe_wallet(self, callback: Callable) -> None:
        if self._ws_private is None:
            self.connect_private()
        self._wallet_callbacks.append(callback)

        def _handle(msg):
            try:
                callback(msg)
            except Exception as e:
                log.error("Wallet callback error: %s", e)

        self._ws_private.wallet_stream(_handle)
        log.info("Subscribed to wallet stream")

    def close(self) -> None:
        with self._lock:
            if self._ws_public:
                try:
                    self._ws_public.exit()
                except Exception:
                    pass
                self._ws_public = None
            if self._ws_private:
                try:
                    self._ws_private.exit()
                except Exception:
                    pass
                self._ws_private = None
            log.info("WebSocket connections closed")
