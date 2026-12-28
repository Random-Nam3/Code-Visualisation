#!/usr/bin/env python3
"""Antigravity Stop lifecycle hook for Python Control Flow Diffs.

Runs when the Antigravity assistant finishes a turn (``Stop`` event). Checks
each active workspace for newly modified or added Python (``.py``) files since
the previous turn and writes an atomic trigger event to
``~/.cache/code-visualisation/stop-event.json`` for the IDE extension to pick up.

Always exits 0 with ``{"decision": "allow"}`` so it never blocks the agent.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

CACHE_DIR = Path.home() / ".cache" / "code-visualisation"
TRIGGER_FILE = CACHE_DIR / "stop-event.json"
STATE_FILE = Path(os.environ.get("PLUGIN_DATA") or CACHE_DIR) / "stop-hook-state.json"


def _find_git_root(directory: Path) -> Path | None:
    if not directory.exists():
        return None
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=directory,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).strip()
        return Path(out).resolve() if out else None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None


def _snapshot_changed_py(repo_root: Path) -> dict[str, str]:
    """Return ``{abs_path: content_fingerprint}`` for all changed/untracked ``.py`` files."""
    try:
        output = subprocess.check_output(
            ["git", "status", "--porcelain=v1", "-uall"],
            cwd=repo_root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return {}

    snapshot: dict[str, str] = {}
    for raw_line in output.splitlines():
        if len(raw_line) < 4:
            continue
        status = raw_line[:2]
        rel = raw_line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        rel = rel.strip('"')
        if not rel.endswith(".py"):
            continue

        full = (repo_root / rel).resolve()
        if full.is_file():
            try:
                digest = hashlib.sha256(full.read_bytes()).hexdigest()[:16]
            except OSError:
                continue
            snapshot[str(full)] = f"{status.strip()}:{digest}"
        elif "D" in status:
            snapshot[str(full)] = "D:deleted"
    return snapshot


def _load_state() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _process_hook(payload: dict[str, Any]) -> None:
    reason = payload.get("terminationReason", "")
    # Only notify after normal turn completions, not cancellations/errors.
    if reason and reason not in ("NO_TOOL_CALL",):
        return

    raw_dirs: list[str] = []
    for ws in payload.get("workspacePaths") or []:
        if isinstance(ws, str) and ws:
            raw_dirs.append(ws)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd and cwd not in raw_dirs:
        raw_dirs.append(cwd)

    if not raw_dirs:
        return

    state = _load_state()
    state_dirty = False
    latest_event: dict[str, Any] | None = None

    seen_repos: set[str] = set()
    for d in raw_dirs:
        repo_root = _find_git_root(Path(d))
        if repo_root is None:
            continue
        repo_key = str(repo_root)
        if repo_key in seen_repos:
            continue
        seen_repos.add(repo_key)

        current = _snapshot_changed_py(repo_root)
        previous = state.get(repo_key, {})

        if current != previous:
            state[repo_key] = current
            state_dirty = True

            # Files whose fingerprint changed/appeared since the last turn.
            newly_changed = [
                fpath
                for fpath, fp in current.items()
                if previous.get(fpath) != fp and not fp.startswith("D:")
            ]
            # Files that were dirty previously and are now reverted/committed clean.
            reverted = [
                fpath
                for fpath in previous
                if fpath not in current
            ]
            if newly_changed or reverted:
                latest_event = {
                    "timestamp": time.time(),
                    "conversationId": payload.get("conversationId", ""),
                    "workspace": repo_key,
                    "files": newly_changed,
                    "revertedFiles": reverted,
                    "allChangedFiles": [
                        fpath for fpath, fp in current.items() if not fp.startswith("D:")
                    ],
                }

    if state_dirty:
        _atomic_write_json(STATE_FILE, state)

    if latest_event is not None:
        _atomic_write_json(TRIGGER_FILE, latest_event)


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
        if isinstance(payload, dict):
            _process_hook(payload)
    except Exception:
        # Never block the assistant from stopping.
        pass

    sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
