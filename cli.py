"""CLI entrypoint for generating HTML control flow and git-diff views.

Used by the Antigravity IDE / VS Code extension (and usable standalone) to
render a Python file or stdin buffer into self-contained HTML on stdout.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

from control_flow import extract_control_flow
from diff import diff_control_flow
from display import render_html


def _read_git_revision(file_path: Path, ref: str) -> str:
    """Return the contents of ``file_path`` at git revision ``ref``."""
    resolved = file_path.resolve()
    repo_root = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=resolved.parent,
            text=True,
            stderr=subprocess.PIPE,
        ).strip()
    )
    rel_path = resolved.relative_to(repo_root).as_posix()
    try:
        return subprocess.check_output(
            ["git", "show", f"{ref}:{rel_path}"],
            cwd=repo_root,
            text=True,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        # Untracked / newly added file not present in `ref` -> diff against empty source.
        if "does not exist" in stderr or "exists on disk, but not in" in stderr:
            return ""
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a Python file's control flow graph or git diff as HTML."
    )
    parser.add_argument(
        "--file",
        required=True,
        help="Path to the Python file being visualised.",
    )
    parser.add_argument(
        "--mode",
        choices=("cfg", "diff"),
        default="cfg",
        help="Render either the current control flow graph ('cfg') or git diff ('diff').",
    )
    parser.add_argument(
        "--ref",
        default="HEAD",
        help="Git revision to diff against when --mode=diff (default: HEAD).",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read the current Python source from stdin instead of disk.",
    )
    parser.add_argument(
        "--output",
        help="Optional output file path (defaults to stdout).",
    )
    args = parser.parse_args(argv)

    file_path = Path(args.file)
    source = sys.stdin.read() if args.stdin else file_path.read_text(encoding="utf-8")

    if args.mode == "diff":
        old_source = _read_git_revision(file_path, args.ref)
        program = diff_control_flow(
            old_source,
            source,
            module_name=file_path.stem,
            source_path=file_path,
        )
        title = f"Control Flow Diff ({args.ref}) — {file_path.name}"
    else:
        program = extract_control_flow(source, module_name=file_path.stem)
        program.source_path = file_path
        title = f"Control Flow — {file_path.name}"

    html_output = render_html(program, title=title)
    if args.output:
        Path(args.output).write_text(html_output, encoding="utf-8")
    else:
        sys.stdout.write(html_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
