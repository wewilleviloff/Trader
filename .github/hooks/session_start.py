"""Inject compact, non-secret Trader v2 context at Copilot session start."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def repository_root(cwd: str | None) -> Path:
    start = Path(cwd).resolve() if cwd else Path.cwd()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=start,
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        return Path(result.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        return Path(__file__).resolve().parents[2]


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        event = {}

    root = repository_root(event.get("cwd"))
    branch = "unknown"
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        branch = result.stdout.strip() or "detached"
    except (OSError, subprocess.SubprocessError):
        pass

    baseline = root / "docs" / "TRADER_V2_BASELINE.md"
    skills = root / ".github" / "skills"
    context = [
        "Trader repository context:",
        "- Target requirements: docs/TRADER_V2_BASELINE.md.",
        "- Existing bot code is legacy and differs from Trader v2; inspect before editing.",
        "- Account/order operations are Demo-only. Public Mainnet market data is allowed, but Live Trading is out of scope.",
        "- Never inspect .env or expose secrets. Do not place Demo orders unless explicitly requested.",
        "- No backtesting engine, paper-trading engine, execution simulator, or ML signal model.",
        "- Keep Strategy, Risk, Order Manager, Position Manager, State Provider, API, and Dashboard responsibilities separate.",
        "- Use closed candles only, Decimal for financial/lot calculations, and exchange-confirmed protection.",
        "- Existing SQLite data and React Dashboard must be preserved.",
        f"- Current branch: {branch}.",
        f"- Baseline document present: {'yes' if baseline.is_file() else 'no'}.",
        f"- Workspace Skills present: {'yes' if skills.is_dir() else 'no'}.",
    ]
    print(json.dumps({"additionalContext": "\n".join(context)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
