"""Conservative Copilot preToolUse policy for obvious high-risk operations."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator
from typing import Any


LIVE_MODE_PATTERNS = (
    re.compile(r"""(?:["']?mode["']?\s*[:=]\s*["']live["'])""", re.IGNORECASE),
    re.compile(r"""--mode(?:=|\s+)live(?:\s|$)""", re.IGNORECASE),
    re.compile(r"""live_trading_enabled\s*[:=]\s*(?:true|1)""", re.IGNORECASE),
)

DESTRUCTIVE_SHELL_PATTERNS = (
    re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE),
    re.compile(r"\bgit\s+clean\s+-[a-z]*f[a-z]*\b", re.IGNORECASE),
    re.compile(r"\bgit\s+push\b[^\n]*(?:--force(?:-with-lease)?|\s-f(?:\s|$))", re.IGNORECASE),
    re.compile(r"\bgit\s+(?:checkout|restore)\s+--\s+\.(?:\s|$)", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\s+(?:/|\.|~|\*)(?:\s|$)", re.IGNORECASE),
    re.compile(r"\bremove-item\b[^\n]*-recurse[^\n]*-force", re.IGNORECASE),
    re.compile(r"\bdrop\s+(?:database|table)\b", re.IGNORECASE),
    re.compile(r"\b(?:rm|del|erase)\b[^\n]*(?:trades\.db|\.sqlite3?\b)", re.IGNORECASE),
)

SHELL_TOOLS = {"bash", "powershell", "terminal", "run_in_terminal", "shell", "exec"}
PATH_KEY_PARTS = ("path", "file", "filename", "filepath", "target", "uri")


def walk_items(value: Any, key: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for child_key, child_value in value.items():
            yield from walk_items(child_value, str(child_key))
    elif isinstance(value, list):
        for child in value:
            yield from walk_items(child, key)
    else:
        yield key.lower(), value


def is_sensitive_env_path(value: str) -> bool:
    normalized = value.strip().strip("'\"").replace("\\", "/").lower()
    normalized = normalized.split("?", 1)[0]
    name = normalized.rsplit("/", 1)[-1]
    return name == ".env" or name.startswith(".env.") and name not in {".env.example", ".env.sample"}


def _deny(reason: str) -> dict[str, str]:
    return {
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }


def evaluate_event(event: dict[str, Any]) -> dict[str, str]:
    tool_name = str(event.get("toolName") or event.get("tool_name") or "").lower()
    args = event.get("toolArgs", event.get("tool_input", {}))
    serialized = json.dumps(args, ensure_ascii=False, default=str)
    lowered = serialized.lower()

    is_shell = (
        tool_name in SHELL_TOOLS
        or any(token in tool_name for token in ("terminal", "bash", "powershell", "shell"))
    )

    for key, value in walk_items(args):
        if isinstance(value, str) and any(part in key for part in PATH_KEY_PARTS):
            if is_sensitive_env_path(value):
                return _deny("Access to secret environment files is blocked. Use .env.example placeholders; never read or expose .env.")

    if is_shell:
        if re.search(r"""(?:cat|type|get-content|gc|more|less|head|tail|open)\s+["']?(?:\./)?\.env(?:\s|$|["'])""", lowered):
            return _deny("Reading .env is blocked. Inspect only placeholder files such as .env.example.")
        if any(pattern.search(lowered) for pattern in DESTRUCTIVE_SHELL_PATTERNS):
            return _deny("This destructive Git/database operation is blocked. Use a targeted, reviewable alternative and preserve user data.")
        if any(pattern.search(lowered) for pattern in LIVE_MODE_PATTERNS):
            return _deny("Live Trading is outside Trader v2 scope and must remain disabled. Use Demo-only account/order configuration.")
        if "api.bybit.com" in lowered and re.search(
            r"\b(?:place_order|create_order|submit_order|order/create|set_trading_stop|cancel_order)\b",
            lowered,
        ):
            return _deny("Order mutation against the Bybit Live REST host is blocked. Account/order operations must use Demo.")

    target_paths = [
        str(value).lower().replace("\\", "/")
        for key, value in walk_items(args)
        if isinstance(value, str) and any(part in key for part in PATH_KEY_PARTS)
    ]
    is_config_target = any(path.endswith(("config.py", "config.yaml", "config.yml", ".env")) for path in target_paths)
    if is_config_target and any(pattern.search(lowered) for pattern in LIVE_MODE_PATTERNS):
        return _deny("A Live Trading setting cannot be enabled in this Trader v2 change.")

    return {}


def main() -> int:
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            event = {}
        decision = evaluate_event(event)
    except Exception:
        decision = _deny("The safety hook could not validate this tool request; stop and inspect it manually.")
    print(json.dumps(decision, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
