"""Structural Control Flow Graph (CFG) diffing for Python source code.

Compares two versions of a Python program and produces a unified
``ProgramControlFlow`` annotated with per-node and per-edge diff metadata:
- ``added``: node/edge exists only in the new version
- ``removed``: node/edge exists only in the old version
- ``modified``: node exists in both versions with partial line additions/removals
- ``unchanged``: node/edge is identical across versions
"""

from __future__ import annotations

from difflib import SequenceMatcher
from pathlib import Path
import subprocess
from typing import Any

from control_flow import extract_control_flow
from models import (
    CFGNode,
    ControlFlowGraph,
    NodeKind,
    ProgramControlFlow,
)


def _compute_line_diff(
    old_snippet: str,
    new_snippet: str,
) -> tuple[bool, bool, list[dict[str, str]]]:
    """Return ``(has_added, has_removed, diff_lines)`` between two snippets."""
    old_lines = old_snippet.splitlines()
    new_lines = new_snippet.splitlines()
    matcher = SequenceMatcher(None, old_lines, new_lines)

    has_added = False
    has_removed = False
    lines: list[dict[str, str]] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for line in new_lines[j1:j2]:
                lines.append({"op": "equal", "text": line})
        elif tag == "delete":
            has_removed = True
            for line in old_lines[i1:i2]:
                lines.append({"op": "remove", "text": line})
        elif tag == "insert":
            has_added = True
            for line in new_lines[j1:j2]:
                lines.append({"op": "add", "text": line})
        elif tag == "replace":
            has_removed = True
            has_added = True
            for line in old_lines[i1:i2]:
                lines.append({"op": "remove", "text": line})
            for line in new_lines[j1:j2]:
                lines.append({"op": "add", "text": line})

    return has_added, has_removed, lines


def _tag_whole_cfg(cfg: ControlFlowGraph, status: str) -> ControlFlowGraph:
    """Clone a CFG marking every non-boundary node and edge with ``status``."""
    out = ControlFlowGraph(
        name=cfg.name,
        qualname=cfg.qualname,
        entry_id=cfg.entry_id,
        exit_id=cfg.exit_id,
        metadata={**cfg.metadata, "diff": status},
    )
    for nid, node in cfg.nodes.items():
        node_status = status if node.kind not in (NodeKind.ENTRY, NodeKind.EXIT) else "unchanged"
        meta = dict(node.metadata)
        meta["diff"] = {
            "status": node_status,
            "has_added": node_status == "added",
            "has_removed": node_status == "removed",
        }
        out.add_node(
            CFGNode(
                id=nid,
                kind=node.kind,
                statements=list(node.statements),
                source_snippet=node.source_snippet,
                span=node.span,
                label=node.label,
                metadata=meta,
            )
        )
    for edge in cfg.edges:
        out.add_edge(
            edge.source_id,
            edge.target_id,
            kind=edge.kind,
            label=edge.label,
            diff=status,
        )
    return out


def _normalize_snippet(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _core_text(node: CFGNode) -> str:
    """Return normalized node text with boilerplate control-flow keywords stripped."""
    text = _normalize_snippet(node.source_snippet or node.label or "")
    if node.kind in (NodeKind.BRANCH, NodeKind.LOOP, NodeKind.RETURN, NodeKind.RAISE):
        for prefix in ("async for ", "async with ", "if ", "elif ", "while ", "for ", "match ", "return ", "raise "):
            if text.startswith(prefix):
                text = text[len(prefix) :]
                break
        text = text.rstrip(":").strip()
    return text


def _match_nodes(
    old_cfg: ControlFlowGraph,
    new_cfg: ControlFlowGraph,
) -> dict[str, str]:
    """Match nodes from ``old_cfg`` to ``new_cfg``, returning ``{old_id: new_id}``."""
    old_ids = list(old_cfg.nodes.keys())
    new_ids = list(new_cfg.nodes.keys())
    old_pos = {nid: idx / max(1, len(old_ids) - 1) for idx, nid in enumerate(old_ids)}
    new_pos = {nid: idx / max(1, len(new_ids) - 1) for idx, nid in enumerate(new_ids)}

    old_preds = {nid: {e.source_id for e in old_cfg.predecessors(nid)} for nid in old_ids}
    old_succs = {nid: {e.target_id for e in old_cfg.successors(nid)} for nid in old_ids}
    new_preds = {nid: {e.source_id for e in new_cfg.predecessors(nid)} for nid in new_ids}
    new_succs = {nid: {e.target_id for e in new_cfg.successors(nid)} for nid in new_ids}

    matches: dict[str, str] = {}
    used_new: set[str] = set()

    # Phase 0: always pair ENTRY and EXIT nodes.
    if old_cfg.entry_id in old_cfg.nodes and new_cfg.entry_id in new_cfg.nodes:
        matches[old_cfg.entry_id] = new_cfg.entry_id
        used_new.add(new_cfg.entry_id)
    if old_cfg.exit_id in old_cfg.nodes and new_cfg.exit_id in new_cfg.nodes:
        matches[old_cfg.exit_id] = new_cfg.exit_id
        used_new.add(new_cfg.exit_id)

    # Phase 1: exact (kind, normalized_snippet) matches.
    old_by_sig: dict[tuple[NodeKind, str], list[str]] = {}
    new_by_sig: dict[tuple[NodeKind, str], list[str]] = {}
    for oid in old_ids:
        if oid in matches:
            continue
        node = old_cfg.nodes[oid]
        sig = (node.kind, _normalize_snippet(node.source_snippet or node.label or ""))
        old_by_sig.setdefault(sig, []).append(oid)
    for nid in new_ids:
        if nid in used_new:
            continue
        node = new_cfg.nodes[nid]
        sig = (node.kind, _normalize_snippet(node.source_snippet or node.label or ""))
        new_by_sig.setdefault(sig, []).append(nid)

    for sig, o_list in old_by_sig.items():
        n_list = new_by_sig.get(sig, [])
        if not n_list:
            continue
        # Pair closest relative positions first.
        pairs = sorted(
            ((abs(old_pos[o] - new_pos[n]), o, n) for o in o_list for n in n_list),
            key=lambda item: item[0],
        )
        for _, oid, nid in pairs:
            if oid in matches or nid in used_new:
                continue
            matches[oid] = nid
            used_new.add(nid)

    # Phase 2: fuzzy/partial matches for modified nodes of the same kind.
    unmatched_old = [oid for oid in old_ids if oid not in matches]
    unmatched_new = [nid for nid in new_ids if nid not in used_new]

    def similarity(oid: str, nid: str) -> float:
        o_node = old_cfg.nodes[oid]
        n_node = new_cfg.nodes[nid]
        if o_node.kind != n_node.kind:
            return 0.0

        o_text = _core_text(o_node)
        n_text = _core_text(n_node)
        seq_ratio = SequenceMatcher(None, o_text, n_text).ratio()

        o_lines = set(o_text.splitlines())
        n_lines = set(n_text.splitlines())
        if o_lines and n_lines:
            line_overlap = len(o_lines & n_lines) / min(len(o_lines), len(n_lines))
        else:
            line_overlap = 0.0

        text_score = max(seq_ratio, line_overlap)

        # Structural context bonus if predecessors or successors are already matched.
        mapped_old_preds = {matches[p] for p in old_preds[oid] if p in matches}
        mapped_old_succs = {matches[s] for s in old_succs[oid] if s in matches}
        pred_match = bool(mapped_old_preds & new_preds[nid])
        succ_match = bool(mapped_old_succs & new_succs[nid])

        bonus = (0.2 if pred_match else 0.0) + (0.2 if succ_match else 0.0)
        pos_penalty = abs(old_pos[oid] - new_pos[nid]) * 0.1

        # Require meaningful core-text similarity (stricter for single-line control nodes).
        is_control = o_node.kind in (NodeKind.BRANCH, NodeKind.LOOP, NodeKind.RETURN, NodeKind.RAISE)
        if is_control:
            if text_score < 0.6 and not (text_score >= 0.4 and (pred_match or succ_match)):
                return 0.0
        elif text_score < 0.45 and not (text_score >= 0.25 and pred_match and succ_match):
            return 0.0
        return text_score + bonus - pos_penalty

    scored_pairs: list[tuple[float, str, str]] = []
    for oid in unmatched_old:
        for nid in unmatched_new:
            score = similarity(oid, nid)
            if score > 0.0:
                scored_pairs.append((score, oid, nid))
    scored_pairs.sort(key=lambda item: item[0], reverse=True)

    for _, oid, nid in scored_pairs:
        if oid in matches or nid in used_new:
            continue
        matches[oid] = nid
        used_new.add(nid)

    return matches


def diff_cfg(
    old_cfg: ControlFlowGraph,
    new_cfg: ControlFlowGraph,
) -> ControlFlowGraph:
    """Merge ``old_cfg`` and ``new_cfg`` into a unified diff ``ControlFlowGraph``."""
    matches = _match_nodes(old_cfg, new_cfg)
    reverse_matches = {nid: oid for oid, nid in matches.items()}

    # Map old node IDs to their unified ID in the merged graph.
    old_to_unified: dict[str, str] = {}
    for oid in old_cfg.nodes:
        old_to_unified[oid] = matches[oid] if oid in matches else f"old_{oid}"

    merged = ControlFlowGraph(
        name=new_cfg.name,
        qualname=new_cfg.qualname,
        entry_id=new_cfg.entry_id,
        exit_id=new_cfg.exit_id,
    )

    any_change = False

    # Add all nodes from new_cfg (unchanged, modified, or added).
    for nid, n_node in new_cfg.nodes.items():
        meta = dict(n_node.metadata)
        if nid in reverse_matches:
            o_node = old_cfg.nodes[reverse_matches[nid]]
            if n_node.kind in (NodeKind.ENTRY, NodeKind.EXIT):
                meta["diff"] = {
                    "status": "unchanged",
                    "has_added": False,
                    "has_removed": False,
                }
                snippet = n_node.source_snippet
            else:
                has_added, has_removed, diff_lines = _compute_line_diff(
                    o_node.source_snippet,
                    n_node.source_snippet,
                )
                if has_added or has_removed:
                    any_change = True
                    meta["diff"] = {
                        "status": "modified",
                        "has_added": has_added,
                        "has_removed": has_removed,
                        "lines": diff_lines,
                    }
                    snippet = "\n".join(
                        (
                            f"+ {entry['text']}"
                            if entry["op"] == "add"
                            else f"- {entry['text']}"
                            if entry["op"] == "remove"
                            else f"  {entry['text']}"
                        )
                        for entry in diff_lines
                    )
                else:
                    meta["diff"] = {
                        "status": "unchanged",
                        "has_added": False,
                        "has_removed": False,
                    }
                    snippet = n_node.source_snippet
        else:
            any_change = True
            meta["diff"] = {
                "status": "added",
                "has_added": True,
                "has_removed": False,
            }
            snippet = n_node.source_snippet

        merged.add_node(
            CFGNode(
                id=nid,
                kind=n_node.kind,
                statements=list(n_node.statements),
                source_snippet=snippet,
                span=n_node.span,
                label=n_node.label,
                metadata=meta,
            )
        )

    # Add removed nodes from old_cfg.
    for oid, o_node in old_cfg.nodes.items():
        if oid in matches:
            continue
        any_change = True
        unified_id = old_to_unified[oid]
        meta = dict(o_node.metadata)
        meta["diff"] = {
            "status": "removed",
            "has_added": False,
            "has_removed": True,
        }
        merged.add_node(
            CFGNode(
                id=unified_id,
                kind=o_node.kind,
                statements=list(o_node.statements),
                source_snippet=o_node.source_snippet,
                span=o_node.span,
                label=o_node.label,
                metadata=meta,
            )
        )

    # Merge edges, classifying each as unchanged, added, or removed.
    old_edge_map: dict[tuple[str, str, Any], tuple[Any, str | None]] = {}
    for edge in old_cfg.edges:
        key = (old_to_unified[edge.source_id], old_to_unified[edge.target_id], edge.kind)
        old_edge_map[key] = (edge.kind, edge.label)

    new_edge_keys: set[tuple[str, str, Any]] = set()
    for edge in new_cfg.edges:
        key = (edge.source_id, edge.target_id, edge.kind)
        new_edge_keys.add(key)
        if key in old_edge_map:
            edge_status = "unchanged"
        else:
            edge_status = "added"
            any_change = True
        merged.add_edge(
            edge.source_id,
            edge.target_id,
            kind=edge.kind,
            label=edge.label,
            diff=edge_status,
        )

    for (u_id, v_id, kind), (_, label) in old_edge_map.items():
        if (u_id, v_id, kind) not in new_edge_keys:
            any_change = True
            merged.add_edge(
                u_id,
                v_id,
                kind=kind,
                label=label,
                diff="removed",
            )

    merged.metadata["diff"] = "modified" if any_change else "unchanged"
    return merged


def diff_control_flow(
    old_source: str,
    new_source: str,
    *,
    module_name: str = "<module>",
    source_path: Path | None = None,
) -> ProgramControlFlow:
    """Diff two Python source strings and return a unified diff ``ProgramControlFlow``."""
    old_prog = extract_control_flow(old_source, module_name=module_name)
    new_prog = extract_control_flow(new_source, module_name=module_name)

    merged_module = diff_cfg(old_prog.module_cfg, new_prog.module_cfg)
    merged_functions: dict[str, ControlFlowGraph] = {}

    seen: set[str] = set()
    for qualname, new_fn in new_prog.functions.items():
        seen.add(qualname)
        if qualname in old_prog.functions:
            merged_functions[qualname] = diff_cfg(old_prog.functions[qualname], new_fn)
        else:
            merged_functions[qualname] = _tag_whole_cfg(new_fn, "added")

    for qualname, old_fn in old_prog.functions.items():
        if qualname not in seen:
            merged_functions[qualname] = _tag_whole_cfg(old_fn, "removed")

    return ProgramControlFlow(
        source_path=source_path,
        module_cfg=merged_module,
        functions=merged_functions,
    )


def diff_control_flow_from_files(
    old_path: str | Path,
    new_path: str | Path,
) -> ProgramControlFlow:
    """Read two Python files from disk and return their unified diff CFG."""
    old_file = Path(old_path)
    new_file = Path(new_path)
    return diff_control_flow(
        old_file.read_text(encoding="utf-8"),
        new_file.read_text(encoding="utf-8"),
        module_name=new_file.stem,
        source_path=new_file,
    )


def diff_against_git(
    path: str | Path,
    *,
    ref: str = "HEAD",
) -> ProgramControlFlow:
    """Diff a working-tree Python file against a git revision (default ``HEAD``)."""
    file_path = Path(path).resolve()
    repo_root = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=file_path.parent,
            text=True,
        ).strip()
    )
    rel_path = file_path.relative_to(repo_root).as_posix()
    old_source = subprocess.check_output(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=repo_root,
        text=True,
    )
    new_source = file_path.read_text(encoding="utf-8")
    return diff_control_flow(
        old_source,
        new_source,
        module_name=file_path.stem,
        source_path=file_path,
    )
