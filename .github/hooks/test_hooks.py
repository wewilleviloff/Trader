"""Unit tests for the repository Copilot hooks; standard library only."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("pre_tool_guard.py")
SPEC = importlib.util.spec_from_file_location("pre_tool_guard", MODULE_PATH)
assert SPEC and SPEC.loader
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class PreToolGuardTests(unittest.TestCase):
    def evaluate(self, tool_name: str, args: dict) -> dict:
        return guard.evaluate_event({"toolName": tool_name, "toolArgs": args})

    def test_blocks_live_mode_in_terminal_request(self) -> None:
        result = self.evaluate("bash", {"mode": "live"})
        self.assertEqual(result.get("permissionDecision"), "deny")

    def test_blocks_live_trading_flag(self) -> None:
        result = self.evaluate("powershell", {"command": "$config.live_trading_enabled = true"})
        self.assertEqual(result.get("permissionDecision"), "deny")

    def test_blocks_secret_env_path(self) -> None:
        result = self.evaluate("read_file", {"file_path": ".env"})
        self.assertEqual(result.get("permissionDecision"), "deny")

    def test_allows_env_example(self) -> None:
        result = self.evaluate("read_file", {"file_path": ".env.example"})
        self.assertEqual(result, {})

    def test_blocks_destructive_git_reset(self) -> None:
        result = self.evaluate("bash", {"command": "git reset --hard HEAD"})
        self.assertEqual(result.get("permissionDecision"), "deny")

    def test_allows_public_mainnet_market_data(self) -> None:
        result = self.evaluate("bash", {"command": "wscat -c wss://stream.bybit.com/v5/public/linear"})
        self.assertEqual(result, {})

    def test_allows_public_market_rest_read(self) -> None:
        result = self.evaluate("bash", {"command": "curl https://api.bybit.com/v5/market/kline"})
        self.assertEqual(result, {})

    def test_blocks_live_order_mutation(self) -> None:
        result = self.evaluate(
            "bash",
            {"command": "client.place_order() # https://api.bybit.com/v5/order/create"},
        )
        self.assertEqual(result.get("permissionDecision"), "deny")

    def test_blocks_database_delete(self) -> None:
        result = self.evaluate("bash", {"command": "rm trades.db"})
        self.assertEqual(result.get("permissionDecision"), "deny")


if __name__ == "__main__":
    unittest.main()
