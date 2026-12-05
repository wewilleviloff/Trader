"""Cheap postToolUse checks; never runs network calls or trading code."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any


PATH_KEY_PARTS = ("path", "file", "filename", "filepath", "target")


def collect_paths(value: Any, key: str = "") -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for child_key, child_value in value.items():
            found.update(collect_paths(child_value, str(child_key)))
    elif isinstance(value, list):
        for child in value:
            found.update(collect_paths(child, key))
    elif isinstance(value, str) and any(part in key.lower() for part in PATH_KEY_PARTS):
        found.add(value)
    return found


def _safe_workspace_path(raw: str, root: Path) -> Path | None:
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve()
        resolved.relative_to(root.resolve())
        return resolved
    except (OSError, ValueError):
        return None


def check_python_file(path: Path) -> str | None:
    try:
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return f"Python syntax check failed for {path.name}: {exc}"
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        event = {}

    cwd = Path(str(event.get("cwd") or Path.cwd())).resolve()
    root = cwd
    paths = collect_paths(event.get("toolArgs", event.get("tool_input", {})))
    messages: list[str] = []
    dashboard_touched = False

    for raw in sorted(paths):
        path = _safe_workspace_path(raw, root)
        if path is None or not path.is_file():
            continue
        if any(part in path.parts for part in (".venv", "venv", "node_modules", "__pycache__")):
            continue
        if path.suffix == ".py":
            issue = check_python_file(path)
            if issue:
                messages.append(issue)
        if path.parts and path.parts[0] == "dashboard" and path.suffix in {".ts", ".tsx", ".css", ".json"}:
            dashboard_touched = True

    if dashboard_touched:
        messages.append("Dashboard files changed: run npm run lint and npm run build from dashboard before declaring completion.")

    output = {"additionalContext": "\n".join(messages)} if messages else {}
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
