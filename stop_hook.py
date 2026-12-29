#!/usr/bin/env python3
"""Antigravity PreInvocation + Stop lifecycle hook for per-turn Python CFG Diffs.

Captures a lightweight baseline snapshot of Python files at the start of each
turn (``PreInvocation`` with ``invocationNum == 0``) and compares against the
post-turn workspace when the turn completes (``Stop``).

If at least one ``.py`` file changed during the turn, saves before/after file
snapshots under ``~/.cache/code-visualisation/blobs/`` and writes an atomic
trigger event to ``~/.cache/code-visualisation/stop-event.json`` so the IDE
extension renders the diff for **just the most recent turn containing a change**.
Turns with no ``.py`` edits leave ``stop-event.json`` untouched.

Always exits 0 with a valid fail-open response so it never blocks the agent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

CACHE_DIR = Path.home() / ".cache" / "code-visualisation"
BLOBS_DIR = CACHE_DIR / "blobs"
TRIGGER_FILE = CACHE_DIR / "stop-event.json"
STATE_DIR = Path(os.environ.get("PLUGIN_DATA") or CACHE_DIR)
STATE_FILE = STATE_DIR / "stop-hook-state.json"
BASELINES_FILE = STATE_DIR / "turn-baselines.json"

MAX_STORED_BASELINES = 25
BLOB_RETENTION_SECONDS = 3600  # Keep unreferenced blobs for at most 1 hour


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _store_blob(data: bytes) -> tuple[str, str]:
    """Persist ``data`` under ``BLOBS_DIR`` keyed by SHA-256 and return ``(sha, path)``."""
    digest = _sha256_bytes(data)
    blob_path = BLOBS_DIR / f"{digest[:24]}.py"
    if not blob_path.exists():
        BLOBS_DIR.mkdir(parents=True, exist_ok=True)
        tmp = BLOBS_DIR / f".{blob_path.name}.{os.getpid()}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, blob_path)
    return digest, str(blob_path)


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


def _git_head(repo_root: Path) -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=repo_root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        ).strip()
        return out or None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None


def _git_show_bytes(repo_root: Path, ref: str, full_path: Path) -> bytes | None:
    """Return raw bytes of ``full_path`` at ``ref``, or ``None`` if absent."""
    try:
        rel_path = full_path.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        return None
    try:
        return subprocess.check_output(
            ["git", "show", f"{ref}:{rel_path}"],
            cwd=repo_root,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None


def _git_diff_py_between(repo_root: Path, old_ref: str, new_ref: str) -> list[str]:
    """Return resolved absolute paths of ``.py`` files differing between two commits."""
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-only", old_ref, new_ref, "--", "*.py"],
            cwd=repo_root,
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return []
    paths: list[str] = []
    for line in out.splitlines():
        rel = line.strip().strip('"')
        if rel.endswith(".py"):
            paths.append(str((repo_root / rel).resolve()))
    return paths


def _snapshot_dirty_py(repo_root: Path) -> dict[str, dict[str, Any]]:
    """Capture ``{abs_path: {sha, blob, deleted, gitStatus}}`` for dirty/untracked ``.py`` files."""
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

    snapshot: dict[str, dict[str, Any]] = {}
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
                content = full.read_bytes()
            except OSError:
                continue
            digest, blob = _store_blob(content)
            snapshot[str(full)] = {
                "sha": digest,
                "blob": blob,
                "deleted": False,
                "gitStatus": status.strip(),
            }
        elif "D" in status:
            digest, blob = _store_blob(b"")
            snapshot[str(full)] = {
                "sha": digest,
                "blob": blob,
                "deleted": True,
                "gitStatus": "D",
            }
    return snapshot


def _capture_repo_snapshot(repo_root: Path) -> dict[str, Any]:
    return {
        "head": _git_head(repo_root),
        "dirty": _snapshot_dirty_py(repo_root),
        "timestamp": time.time(),
    }


def _collect_repos(payload: dict[str, Any]) -> list[Path]:
    raw_dirs: list[str] = []
    for ws in payload.get("workspacePaths") or []:
        if isinstance(ws, str) and ws:
            raw_dirs.append(ws)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd and cwd not in raw_dirs:
        raw_dirs.append(cwd)

    repos: list[Path] = []
    seen: set[str] = set()
    for d in raw_dirs:
        repo_root = _find_git_root(Path(d))
        if repo_root is None:
            continue
        key = str(repo_root)
        if key not in seen:
            seen.add(key)
            repos.append(repo_root)
    return repos


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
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


def _read_before_bytes(
    repo_root: Path,
    fpath: str,
    baseline_repo: dict[str, Any],
) -> tuple[bytes, bool]:
    """Return ``(bytes, existed_before)`` for ``fpath`` at the start of the turn."""
    dirty_before = baseline_repo.get("dirty")
    if isinstance(dirty_before, dict) and fpath in dirty_before:
        entry = dirty_before[fpath]
        if isinstance(entry, dict):
            if entry.get("deleted"):
                return b"", False
            blob_path = entry.get("blob")
            if isinstance(blob_path, str):
                try:
                    return Path(blob_path).read_bytes(), True
                except OSError:
                    pass

    head_before = baseline_repo.get("head")
    if isinstance(head_before, str) and head_before:
        committed = _git_show_bytes(repo_root, head_before, Path(fpath))
        if committed is not None:
            return committed, True

    return b"", False


def _read_after_bytes(fpath: str) -> tuple[bytes, bool]:
    """Return ``(bytes, exists_now)`` for ``fpath`` on disk."""
    p = Path(fpath)
    if p.is_file():
        try:
            return p.read_bytes(), True
        except OSError:
            pass
    return b"", False


def _prune_old_blobs() -> None:
    """Remove old unreferenced blobs so ``BLOBS_DIR`` stays bounded."""
    if not BLOBS_DIR.is_dir():
        return
    referenced: set[str] = set()

    trigger = _load_json(TRIGGER_FILE)
    diffs = trigger.get("diffs")
    if isinstance(diffs, dict):
        for info in diffs.values():
            if isinstance(info, dict):
                for key in ("beforeBlob", "afterBlob"):
                    val = info.get(key)
                    if isinstance(val, str):
                        referenced.add(val)

    for store in (_load_json(BASELINES_FILE), _load_json(STATE_FILE)):
        for bucket in store.values():
            repos = bucket.get("repos") if isinstance(bucket, dict) and "repos" in bucket else {"_": bucket}
            if not isinstance(repos, dict):
                continue
            for repo_snap in repos.values():
                dirty = repo_snap.get("dirty") if isinstance(repo_snap, dict) else None
                if isinstance(dirty, dict):
                    for entry in dirty.values():
                        if isinstance(entry, dict) and isinstance(entry.get("blob"), str):
                            referenced.add(entry["blob"])

    cutoff = time.time() - BLOB_RETENTION_SECONDS
    for blob in BLOBS_DIR.iterdir():
        if not blob.is_file() or str(blob) in referenced:
            continue
        try:
            if blob.stat().st_mtime < cutoff:
                blob.unlink(missing_ok=True)
        except OSError:
            pass


def _process_pre_invocation(payload: dict[str, Any]) -> None:
    """Snapshot the workspace once at the start of a turn (``invocationNum == 0``)."""
    if payload.get("invocationNum", 0) != 0:
        return

    repos = _collect_repos(payload)
    if not repos:
        return

    conv_id = str(payload.get("conversationId") or "default")
    baselines = _load_json(BASELINES_FILE)
    baselines[conv_id] = {
        "timestamp": time.time(),
        "repos": {str(repo): _capture_repo_snapshot(repo) for repo in repos},
    }

    # Keep only the most recent baselines to avoid unbounded growth.
    if len(baselines) > MAX_STORED_BASELINES:
        ordered = sorted(
            baselines.items(),
            key=lambda kv: kv[1].get("timestamp", 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        baselines = dict(ordered[:MAX_STORED_BASELINES])

    _atomic_write_json(BASELINES_FILE, baselines)


def _process_stop(payload: dict[str, Any]) -> None:
    reason = payload.get("terminationReason", "")
    # Only notify after normal turn completions, not cancellations/errors.
    if reason and reason not in ("NO_TOOL_CALL",):
        return

    repos = _collect_repos(payload)
    if not repos:
        return

    conv_id = str(payload.get("conversationId") or "default")
    baselines = _load_json(BASELINES_FILE)
    conv_baseline = baselines.pop(conv_id, None)
    if conv_baseline is not None:
        _atomic_write_json(BASELINES_FILE, baselines)
    baseline_repos = (
        conv_baseline.get("repos", {})
        if isinstance(conv_baseline, dict)
        else {}
    )

    state = _load_json(STATE_FILE)
    state_dirty = False
    latest_event: dict[str, Any] | None = None

    for repo_root in repos:
        repo_key = str(repo_root)
        current_snap = _capture_repo_snapshot(repo_root)

        # Prefer the PreInvocation turn-start baseline; fall back to the
        # previous Stop snapshot if PreInvocation did not run for this turn.
        baseline_repo = baseline_repos.get(repo_key)
        if not isinstance(baseline_repo, dict):
            prev_state = state.get(repo_key)
            if isinstance(prev_state, dict) and "dirty" in prev_state:
                baseline_repo = prev_state
            else:
                baseline_repo = {"head": current_snap.get("head"), "dirty": {}}

        if state.get(repo_key) != current_snap:
            state[repo_key] = current_snap
            state_dirty = True

        dirty_before = baseline_repo.get("dirty") if isinstance(baseline_repo.get("dirty"), dict) else {}
        dirty_after = current_snap.get("dirty") if isinstance(current_snap.get("dirty"), dict) else {}

        candidates: list[str] = []
        seen_candidates: set[str] = set()
        for fpath in (*dirty_after.keys(), *dirty_before.keys()):
            if fpath not in seen_candidates:
                seen_candidates.add(fpath)
                candidates.append(fpath)

        head_before = baseline_repo.get("head")
        head_after = current_snap.get("head")
        if (
            isinstance(head_before, str)
            and isinstance(head_after, str)
            and head_before != head_after
        ):
            for fpath in _git_diff_py_between(repo_root, head_before, head_after):
                if fpath not in seen_candidates:
                    seen_candidates.add(fpath)
                    candidates.append(fpath)

        turn_files: list[str] = []
        turn_diffs: dict[str, dict[str, Any]] = {}

        for fpath in candidates:
            before_bytes, existed_before = _read_before_bytes(repo_root, fpath, baseline_repo)
            after_bytes, exists_after = _read_after_bytes(fpath)

            if _sha256_bytes(before_bytes) == _sha256_bytes(after_bytes):
                continue

            _, before_blob = _store_blob(before_bytes)
            _, after_blob = _store_blob(after_bytes)

            if not existed_before and exists_after:
                status = "added"
            elif existed_before and not exists_after:
                status = "removed"
            else:
                status = "modified"

            turn_files.append(fpath)
            turn_diffs[fpath] = {
                "beforeBlob": before_blob,
                "afterBlob": after_blob,
                "status": status,
            }

        if turn_files:
            latest_event = {
                "timestamp": time.time(),
                "conversationId": conv_id,
                "workspace": repo_key,
                "files": turn_files,
                "diffs": turn_diffs,
                "allChangedFiles": [
                    fpath
                    for fpath, entry in dirty_after.items()
                    if isinstance(entry, dict) and not entry.get("deleted")
                ],
            }

    if state_dirty:
        _atomic_write_json(STATE_FILE, state)

    if latest_event is not None:
        _atomic_write_json(TRIGGER_FILE, latest_event)
        _prune_old_blobs()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--event", choices=("pre-invocation", "stop"), default=None)
    args, _ = parser.parse_known_args(argv)

    event_kind = args.event
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
        if isinstance(payload, dict):
            if event_kind is None:
                hook_name = payload.get("hookEventName", "")
                event_kind = "pre-invocation" if hook_name == "PreInvocation" else "stop"

            if event_kind == "pre-invocation":
                _process_pre_invocation(payload)
            else:
                _process_stop(payload)
    except Exception:
        # Never block the assistant.
        pass

    if event_kind == "pre-invocation":
        sys.stdout.write("{}\n")
    else:
        sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
