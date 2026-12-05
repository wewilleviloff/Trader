"""Final lightweight checks before Copilot completes a turn."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path


def run_git(root: Path, *args: str) -> list[str]:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        event = {}

    if event.get("stop_hook_active") is True:
        print(json.dumps({"decision": "allow"}))
        return 0

    cwd = Path(str(event.get("cwd") or Path.cwd())).resolve()
    root_lines = run_git(cwd, "rev-parse", "--show-toplevel")
    root = Path(root_lines[0]).resolve() if root_lines else cwd

    problems: list[str] = []
    try:
        result = subprocess.run(
            ["git", "diff", "--check", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if result.returncode != 0:
            problems.append("Whitespace/conflict-marker check failed: " + (result.stdout + result.stderr).strip()[:1200])
    except (OSError, subprocess.SubprocessError) as exc:
        problems.append(f"Could not run git diff check: {exc}")

    changed = set(run_git(root, "diff", "--name-only", "HEAD"))
    changed.update(run_git(root, "ls-files", "--others", "--exclude-standard"))
    python_files = sorted(path for path in changed if path.endswith(".py") and ".venv/" not in path and "node_modules/" not in path)

    for relative in python_files[:100]:
        path = root / relative
        if not path.is_file():
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            problems.append(f"Python syntax check failed for {relative}: {exc}")

    if problems:
        reason = (
            "Before finishing, fix or explicitly explain these repository checks: "
            + " | ".join(problems[:8])
            + ". Re-run the checks and report the actual result."
        )
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    else:
        print(json.dumps({"decision": "allow"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
