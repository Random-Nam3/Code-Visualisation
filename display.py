"""HTML flowchart visualizer for Control Flow Graphs (CFGs).

Generates a standalone, zero-dependency HTML file containing a minimalist,
dark-mode interactive SVG flowchart viewer with pan/zoom, scope switching,
and non-overlapping layered routing.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Union

from models import ControlFlowGraph, ProgramControlFlow

GraphInput = Union[ProgramControlFlow, ControlFlowGraph]


def _normalize_program(graph: GraphInput) -> ProgramControlFlow:
    """Wrap a single ``ControlFlowGraph`` in a ``ProgramControlFlow`` if needed."""
    if isinstance(graph, ProgramControlFlow):
        return graph
    return ProgramControlFlow(source_path=None, module_cfg=graph, functions={})


def _safe_json_for_script(data: object) -> str:
    """Serialize JSON safely for embedding inside an HTML ``<script>`` tag."""
    return json.dumps(data).replace("</", "<\\/")


def render_html(
    graph: GraphInput,
    *,
    title: str | None = None,
) -> str:
    """Render a ``ProgramControlFlow`` or ``ControlFlowGraph`` as standalone HTML."""
    program = _normalize_program(graph)
    page_title = title or (
        f"Control Flow — {program.source_path.name}"
        if program.source_path is not None
        else f"Control Flow — {program.module_cfg.name}"
    )
    payload = _safe_json_for_script(program.to_dict())
    escaped_title = html.escape(page_title)

    return _HTML_TEMPLATE.replace("__TITLE__", escaped_title).replace(
        "__CFG_DATA__", payload
    )


def write_html(
    graph: GraphInput,
    output_path: str | Path,
    *,
    title: str | None = None,
) -> Path:
    """Generate the HTML view and write it to ``output_path``."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(graph, title=title), encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Standalone HTML / CSS / SVG / JS Template
# ---------------------------------------------------------------------------

_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__TITLE__</title>
  <style>
    :root {
      --bg: #13151a;
      --bar-bg: #171a21;
      --node-bg: #1c2029;
      --node-bg-hover: #222733;
      --pill-bg: #181b22;
      --border: #282e3b;
      --border-strong: #3a4356;
      --text: #e3e8f2;
      --text-muted: #7a8398;
      --accent: #7aa2f7;
      --code-font: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --ui-font: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }

    body {
      font-family: var(--ui-font);
      background: var(--bg);
      color: var(--text);
      height: 100vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      -webkit-font-smoothing: antialiased;
    }

    /* Ultra-slim top bar */
    header {
      height: 44px;
      background: var(--bar-bg);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      gap: 12px;
      flex-shrink: 0;
    }

    .scope-wrap {
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }

    select#scope-select {
      appearance: none;
      -webkit-appearance: none;
      font-family: var(--code-font);
      font-size: 13px;
      font-weight: 500;
      color: var(--text);
      background: transparent;
      border: 1px solid transparent;
      border-radius: 6px;
      padding: 4px 26px 4px 8px;
      cursor: pointer;
      outline: none;
      background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%237a8398' d='M3 4.5l3 3 3-3' stroke='%237a8398' stroke-width='1.3' stroke-linecap='round' stroke-linejoin='round' fill-opacity='0'/%3E%3C/svg%3E");
      background-repeat: no-repeat;
      background-position: right 8px center;
      transition: background-color 0.12s ease, border-color 0.12s ease;
    }

    select#scope-select:hover,
    select#scope-select:focus {
      background-color: var(--node-bg);
      border-color: var(--border);
    }

    select#scope-select option {
      background: var(--bar-bg);
      color: var(--text);
    }

    .scope-meta {
      font-size: 11px;
      color: var(--text-muted);
      white-space: nowrap;
    }

    /* Full flat canvas */
    .canvas-wrap {
      flex: 1;
      position: relative;
      overflow: hidden;
      background: var(--bg);
      cursor: grab;
    }

    .canvas-wrap.dragging { cursor: grabbing; }

    svg#graph-svg {
      width: 100%;
      height: 100%;
      display: block;
      background: var(--bg);
      user-select: none;
    }

    /* SVG Graph elements */
    .cfg-node { cursor: default; }
    .cfg-node.clickable { cursor: pointer; }

    .cfg-node .node-box {
      fill: var(--node-bg);
      stroke-width: 1.25;
      transition: fill 0.12s ease, stroke-width 0.12s ease;
    }

    .cfg-node.pill .node-box {
      fill: var(--pill-bg);
    }

    .cfg-node.diff-added .node-box { fill: #123828; }
    .cfg-node.diff-removed {
      opacity: 0.78;
    }
    .cfg-node.diff-removed:hover {
      opacity: 1;
    }
    .cfg-node.diff-removed .node-box {
      fill: #3b151e;
      stroke-dasharray: 5, 3;
    }
    .cfg-node.diff-removed .node-code {
      fill: #d98d97;
      text-decoration: line-through;
    }
    .cfg-node.diff-stripe-add .node-box { fill: url(#diff-stripe-add); }
    .cfg-node.diff-stripe-remove .node-box { fill: url(#diff-stripe-remove); }
    .cfg-node.diff-stripe-both .node-box { fill: url(#diff-stripe-both); }

    .cfg-node:not(.diff-styled):hover .node-box {
      fill: var(--node-bg-hover);
      stroke-width: 1.75;
    }

    .cfg-node.diff-styled:hover .node-box {
      stroke-width: 2;
    }

    .cfg-node.diff-unchanged {
      opacity: 0.68;
    }

    .cfg-node.diff-unchanged:hover {
      opacity: 1;
    }

    .cfg-node .node-code {
      font-family: var(--code-font);
      font-size: 12.5px;
      fill: var(--text);
      white-space: pre;
    }

    .cfg-node .node-code.diff-line-add { fill: #82ebba; }
    .cfg-node .node-code.diff-line-remove {
      fill: #f596a0;
      text-decoration: line-through;
    }
    .cfg-node .node-code.diff-line-muted { fill: var(--text-muted); }

    .diff-summary {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-family: var(--code-font);
      font-size: 11px;
    }
    .diff-stat-add { color: #58b88a; }
    .diff-stat-remove { color: #db6b75; }
    .diff-stat-mod { color: #9ea8bd; }

    .cfg-node .node-line {
      font-family: var(--code-font);
      font-size: 10px;
      fill: var(--text-muted);
    }

    .cfg-node .node-pill-label {
      font-family: var(--ui-font);
      font-size: 11.5px;
      font-weight: 500;
      letter-spacing: 0.02em;
      fill: var(--text-muted);
    }

    .cfg-node .jump-icon {
      font-family: var(--ui-font);
      font-size: 11px;
      fill: var(--accent);
    }

    .cfg-edge path {
      fill: none;
      stroke-width: 1.5;
      opacity: 0.85;
      transition: opacity 0.12s ease, stroke-width 0.12s ease;
    }

    .cfg-edge.diff-removed path { opacity: 0.72; }
    .cfg-edge.diff-unchanged path { opacity: 0.45; }
    .cfg-edge.dimmed path { opacity: 0.16; }
    .cfg-edge.highlighted path {
      opacity: 1;
      stroke-width: 2.2;
    }

    .cfg-edge-label { transition: opacity 0.12s ease; }
    .cfg-edge-label.dimmed { opacity: 0.16; }

    .edge-label-halo {
      fill: var(--bg);
      stroke: none;
    }

    .edge-label-text {
      font-family: var(--ui-font);
      font-size: 10.5px;
      font-weight: 500;
      text-anchor: middle;
      dominant-baseline: central;
    }
  </style>
</head>
<body>
  <header>
    <div class="scope-wrap">
      <select id="scope-select" aria-label="Select function or module scope"></select>
      <span class="scope-meta" id="scope-meta"></span>
    </div>
  </header>

  <div class="canvas-wrap" id="canvas-wrap" title="Drag to pan · Scroll to zoom · Double-click to fit">
    <svg id="graph-svg" preserveAspectRatio="none">
      <defs>
        <pattern id="diff-stripe-add" width="28" height="28" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="28" height="28" fill="#181c24" />
          <rect width="14" height="28" fill="#145238" />
        </pattern>
        <pattern id="diff-stripe-remove" width="28" height="28" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="28" height="28" fill="#181c24" />
          <rect width="14" height="28" fill="#5e1d2b" />
        </pattern>
        <pattern id="diff-stripe-both" width="32" height="32" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="32" height="32" fill="#13151a" />
          <rect x="0" width="14" height="32" fill="#145238" />
          <rect x="16" width="14" height="32" fill="#5e1d2b" />
        </pattern>
      </defs>
      <defs id="svg-defs"></defs>
      <rect id="bg-rect" x="0" y="0" width="100%" height="100%" fill="var(--bg)" pointer-events="none" />
      <g id="viewport"></g>
    </svg>
  </div>

  <script type="application/json" id="cfg-data">__CFG_DATA__</script>
  <script>
    (function () {
      const program = JSON.parse(document.getElementById("cfg-data").textContent);

      // Antigravity-inspired muted dark palette: restrained slate nodes with quiet semantic accents.
      const NODE_STROKES = {
        entry:   "#363e52",
        exit:    "#363e52",
        block:   "#2e3545",
        branch:  "#5c78c4",
        loop:    "#7b6fd6",
        try:     "#468ca6",
        except:  "#c4745c",
        finally: "#468ca6",
        return:  "#3f8f6f",
        raise:   "#c45c68",
      };

      const EDGE_STYLES = {
        fallthrough: { color: "#555f75", dash: "" },
        true:        { color: "#58b88a", dash: "" },
        false:       { color: "#db6b75", dash: "" },
        case:        { color: "#7aa2f7", dash: "" },
        loop_body:   { color: "#7aa2f7", dash: "" },
        loop_back:   { color: "#9b8cf0", dash: "5,4" },
        loop_exit:   { color: "#57b3bf", dash: "" },
        break:       { color: "#d49b57", dash: "5,4" },
        continue:    { color: "#6bb4db", dash: "4,4" },
        exception:   { color: "#db6b75", dash: "4,3" },
        return:      { color: "#58b88a", dash: "" },
      };

      // Build ordered map of all graphs.
      const graphs = new Map();
      graphs.set(program.module_cfg.qualname, program.module_cfg);
      for (const [qualname, cfg] of Object.entries(program.functions || {})) {
        graphs.set(qualname, cfg);
      }

      const vscodeApi = typeof acquireVsCodeApi === "function" ? acquireVsCodeApi() : null;
      const savedState = vscodeApi ? vscodeApi.getState() : null;
      const allKeys = Array.from(graphs.keys());
      const firstChangedKey = allKeys.find((k) => {
        const d = graphs.get(k).metadata && graphs.get(k).metadata.diff;
        return d && d !== "unchanged";
      });
      let activeKey =
        savedState && savedState.activeKey && graphs.has(savedState.activeKey)
          ? savedState.activeKey
          : firstChangedKey || (allKeys.length > 1 ? allKeys[1] : allKeys[0]);

      // Viewport transform & node expand/collapse state.
      let scale = 1;
      let tx = 0;
      let ty = 0;
      let contentBounds = { width: 800, height: 600 };
      const expandedNodes = new Set();

      const svg = document.getElementById("graph-svg");
      const defs = document.getElementById("svg-defs");
      const bgRect = document.getElementById("bg-rect");
      const viewport = document.getElementById("viewport");
      const canvasWrap = document.getElementById("canvas-wrap");
      const scopeSelect = document.getElementById("scope-select");
      const scopeMeta = document.getElementById("scope-meta");

      function svgEl(tag, attrs = {}) {
        const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [k, v] of Object.entries(attrs)) {
          el.setAttribute(k, String(v));
        }
        return el;
      }

      function initMarkers() {
        defs.innerHTML = "";
        const markerColors = {};
        for (const [kind, style] of Object.entries(EDGE_STYLES)) {
          markerColors[kind] = style.color;
        }
        markerColors["diff-added"] = "#58b88a";
        markerColors["diff-removed"] = "#db6b75";

        for (const [idKey, color] of Object.entries(markerColors)) {
          const marker = svgEl("marker", {
            id: `arrow-${idKey}`,
            viewBox: "0 0 10 10",
            refX: "8.5",
            refY: "5",
            markerWidth: "6",
            markerHeight: "6",
            orient: "auto-start-reverse",
          });
          marker.appendChild(
            svgEl("path", { d: "M 0 1.5 L 8.5 5 L 0 8.5 z", fill: color })
          );
          defs.appendChild(marker);
        }
      }

      function initScopeSelect() {
        scopeSelect.innerHTML = "";
        const prefixMap = { added: "+ ", removed: "- ", modified: "~ " };
        for (const [key, cfg] of graphs.entries()) {
          const opt = document.createElement("option");
          opt.value = key;
          const diffStatus = cfg.metadata && cfg.metadata.diff;
          const prefix = prefixMap[diffStatus] || "";
          opt.textContent = `${prefix}${key}`;
          scopeSelect.appendChild(opt);
        }
        scopeSelect.value = activeKey;
      }

      function clipLine(line, maxChars = 60) {
        return line.length > maxChars ? line.slice(0, maxChars - 3) + "..." : line;
      }

      function expandKey(nodeId) {
        return `${activeKey}::${nodeId}`;
      }

      function getNodeDisplayInfo(node) {
        if (node.kind === "entry" || node.kind === "exit") {
          return {
            lines: [{ text: node.label || node.kind.toUpperCase(), op: "equal" }],
            collapsible: false,
            expanded: false,
          };
        }
        const diffLines = node.metadata && node.metadata.diff && node.metadata.diff.lines;
        const MAX_LINES = 16;
        const isExpanded = expandedNodes.has(expandKey(node.id));
        const maxChars = isExpanded ? 110 : 60;

        if (Array.isArray(diffLines) && diffLines.length > 0) {
          const collapsible = diffLines.length > MAX_LINES;
          if (!collapsible || isExpanded) {
            const entries = diffLines.map((d) => ({
              text: clipLine((d.op === "add" ? "+ " : d.op === "remove" ? "- " : "  ") + d.text, maxChars),
              op: d.op,
            }));
            if (collapsible && isExpanded) {
              entries.push({ text: "▲ double-click to collapse", op: "muted" });
            }
            return {
              lines: entries.length ? entries : [{ text: "", op: "equal" }],
              collapsible,
              expanded: isExpanded,
            };
          }

          // Collapsed diff node: keep changed lines + 1 line of surrounding context.
          let entries = [];
          const keep = new Array(diffLines.length).fill(false);
          for (let i = 0; i < diffLines.length; i++) {
            if (diffLines[i].op !== "equal") {
              if (i > 0) keep[i - 1] = true;
              keep[i] = true;
              if (i + 1 < diffLines.length) keep[i + 1] = true;
            }
          }
          let skipped = 0;
          for (let i = 0; i < diffLines.length; i++) {
            if (keep[i]) {
              if (skipped > 0) {
                entries.push({ text: `  … (${skipped} unchanged lines)`, op: "muted" });
                skipped = 0;
              }
              const d = diffLines[i];
              entries.push({
                text: clipLine((d.op === "add" ? "+ " : d.op === "remove" ? "- " : "  ") + d.text, maxChars),
                op: d.op,
              });
            } else {
              skipped++;
            }
          }
          if (skipped > 0) {
            entries.push({ text: `  … (${skipped} unchanged lines)`, op: "muted" });
          }
          if (entries.length > MAX_LINES - 1) {
            const hidden = entries.length - (MAX_LINES - 2);
            entries = entries.slice(0, MAX_LINES - 2);
            entries.push({ text: `  … (+${hidden} more lines)`, op: "muted" });
          }
          entries.push({ text: "▼ double-click to expand", op: "muted" });
          return {
            lines: entries.length ? entries : [{ text: "", op: "equal" }],
            collapsible: true,
            expanded: false,
          };
        }

        const raw = node.source_snippet || node.label || node.id;
        const rawLines = raw.split("\n");
        const collapsible = rawLines.length > MAX_LINES;
        if (!collapsible || isExpanded) {
          const entries = rawLines.map((l) => ({ text: clipLine(l, maxChars), op: "equal" }));
          if (collapsible && isExpanded) {
            entries.push({ text: "▲ double-click to collapse", op: "muted" });
          }
          return { lines: entries, collapsible, expanded: isExpanded };
        }

        const shown = rawLines.slice(0, MAX_LINES - 2).map((l) => ({ text: clipLine(l, maxChars), op: "equal" }));
        shown.push({ text: `… (+${rawLines.length - (MAX_LINES - 2)} more lines · double-click to expand)`, op: "muted" });
        return { lines: shown, collapsible: true, expanded: false };
      }

      function formatSpan(span) {
        if (!span) return "";
        return span.start_line === span.end_line
          ? `L${span.start_line}`
          : `L${span.start_line}-${span.end_line}`;
      }

      // 1D order-preserving placement via Pool Adjacent Violators (isotonic regression).
      function packRow(desiredCenters, widths, gap) {
        const n = desiredCenters.length;
        if (n === 0) return [];
        const offsets = new Array(n);
        let acc = 0;
        for (let i = 0; i < n; i++) {
          offsets[i] = acc;
          acc += widths[i] + gap;
        }
        const blocks = [];
        for (let i = 0; i < n; i++) {
          const z = desiredCenters[i] - widths[i] / 2 - offsets[i];
          blocks.push({ sum: z, count: 1 });
          while (blocks.length >= 2) {
            const b = blocks[blocks.length - 1];
            const a = blocks[blocks.length - 2];
            if (a.sum / a.count > b.sum / b.count) {
              a.sum += b.sum;
              a.count += b.count;
              blocks.pop();
            } else {
              break;
            }
          }
        }
        const xs = new Array(n);
        let idx = 0;
        for (const blk of blocks) {
          const val = blk.sum / blk.count;
          for (let k = 0; k < blk.count; k++) {
            xs[idx] = val + offsets[idx];
            idx++;
          }
        }
        return xs;
      }

      // Compute layered Sugiyama-style layout with dummy nodes, crossing reduction,
      // PAV horizontal alignment, and nested non-overlapping back-edge lanes.
      function computeLayout(cfg) {
        const nodeIds = Object.keys(cfg.nodes);
        const outAdj = new Map(nodeIds.map((id) => [id, []]));
        const inAdj = new Map(nodeIds.map((id) => [id, []]));

        cfg.edges.forEach((e, idx) => {
          outAdj.get(e.source_id)?.push({ edge: e, idx });
          inAdj.get(e.target_id)?.push({ edge: e, idx });
        });

        // 1. Identify back-edges via DFS + explicit loop_back/continue kinds.
        const backEdgeIndices = new Set();
        const visited = new Set();
        const onStack = new Set();

        function dfs(u) {
          visited.add(u);
          onStack.add(u);
          for (const { edge, idx } of outAdj.get(u) || []) {
            const v = edge.target_id;
            if (
              edge.kind === "loop_back" ||
              edge.kind === "continue" ||
              u === v ||
              onStack.has(v)
            ) {
              backEdgeIndices.add(idx);
            } else if (!visited.has(v)) {
              dfs(v);
            }
          }
          onStack.delete(u);
        }
        if (cfg.nodes[cfg.entry_id]) dfs(cfg.entry_id);
        for (const id of nodeIds) {
          if (!visited.has(id)) dfs(id);
        }

        // 2. Assign layers (longest path in forward DAG).
        const layer = new Map();
        const dagOut = new Map(nodeIds.map((id) => [id, []]));
        const inDeg = new Map(nodeIds.map((id) => [id, 0]));

        cfg.edges.forEach((e, idx) => {
          if (backEdgeIndices.has(idx)) return;
          dagOut.get(e.source_id)?.push({ edge: e, idx });
          inDeg.set(e.target_id, (inDeg.get(e.target_id) || 0) + 1);
        });

        const queue = [];
        for (const id of nodeIds) {
          if ((inDeg.get(id) || 0) === 0) {
            layer.set(id, 0);
            queue.push(id);
          }
        }
        while (queue.length) {
          const u = queue.shift();
          const uLayer = layer.get(u) || 0;
          for (const { edge: e } of dagOut.get(u) || []) {
            const v = e.target_id;
            layer.set(v, Math.max(layer.get(v) || 0, uLayer + 1));
            inDeg.set(v, inDeg.get(v) - 1);
            if (inDeg.get(v) === 0) queue.push(v);
          }
        }
        for (const id of nodeIds) {
          if (!layer.has(id)) layer.set(id, 0);
        }

        // Ensure EXIT is on the bottom layer by itself when other nodes exist.
        let maxNonExit = 0;
        for (const [id, l] of layer.entries()) {
          if (id !== cfg.exit_id) maxNonExit = Math.max(maxNonExit, l);
        }
        if (cfg.nodes[cfg.exit_id] && nodeIds.length > 1) {
          layer.set(cfg.exit_id, Math.max(layer.get(cfg.exit_id) || 0, maxNonExit + 1));
        }

        // 3. Insert virtual dummy nodes for forward edges spanning > 1 layer.
        const maxLayer = Math.max(0, ...layer.values());
        const layers = Array.from({ length: maxLayer + 1 }, () => []);
        const isDummy = new Set();
        const vOut = new Map();
        const vIn = new Map();
        const edgeChains = new Map();

        function ensureVNode(id) {
          if (!vOut.has(id)) vOut.set(id, []);
          if (!vIn.has(id)) vIn.set(id, []);
        }

        for (const id of nodeIds) {
          ensureVNode(id);
          layers[layer.get(id)].push(id);
        }

        cfg.edges.forEach((e, idx) => {
          if (backEdgeIndices.has(idx)) return;
          const lu = layer.get(e.source_id);
          const lv = layer.get(e.target_id);
          const chain = [e.source_id];
          for (let l = lu + 1; l < lv; l++) {
            const did = `__dummy_${idx}_${l}`;
            isDummy.add(did);
            ensureVNode(did);
            layers[l].push(did);
            chain.push(did);
          }
          chain.push(e.target_id);
          edgeChains.set(idx, chain);

          for (let i = 0; i < chain.length - 1; i++) {
            const a = chain[i];
            const b = chain[i + 1];
            vOut.get(a).push({ to: b, kind: i === 0 ? e.kind : "fallthrough" });
            vIn.get(b).push({ from: a, kind: i === 0 ? e.kind : "fallthrough" });
          }
        });

        // 4. Crossing minimization (biased init + multi-pass barycenter + adjacent swaps).
        const edgeBias = {
          true: -0.35,
          loop_body: -0.35,
          fallthrough: 0,
          case: 0,
          false: 0.35,
          loop_exit: 0.35,
          break: 0.4,
          exception: 0.5,
        };

        const orderIndex = new Map();
        const syncOrder = (l) => layers[l].forEach((id, i) => orderIndex.set(id, i));
        for (let l = 0; l < layers.length; l++) syncOrder(l);

        for (let l = 1; l < layers.length; l++) {
          layers[l].sort((a, b) => {
            const score = (id) => {
              const preds = vIn.get(id) || [];
              if (!preds.length) return orderIndex.get(id) ?? 0;
              let sum = 0;
              for (const p of preds) {
                sum += (orderIndex.get(p.from) ?? 0) + (edgeBias[p.kind] || 0);
              }
              return sum / preds.length;
            };
            return score(a) - score(b);
          });
          syncOrder(l);
        }

        function countLayerCrossings(upperIdx, lowerIdx) {
          const edges = [];
          for (const u of layers[upperIdx]) {
            const ui = orderIndex.get(u);
            for (const { to } of vOut.get(u) || []) {
              const vi = orderIndex.get(to);
              if (vi !== undefined) edges.push([ui, vi]);
            }
          }
          let crossings = 0;
          for (let i = 0; i < edges.length; i++) {
            for (let j = i + 1; j < edges.length; j++) {
              const [u1, v1] = edges[i];
              const [u2, v2] = edges[j];
              if ((u1 < u2 && v1 > v2) || (u1 > u2 && v1 < v2)) crossings++;
            }
          }
          return crossings;
        }

        function localSwapRefine(l) {
          let improved = true;
          while (improved) {
            improved = false;
            for (let i = 0; i < layers[l].length - 1; i++) {
              const before =
                (l > 0 ? countLayerCrossings(l - 1, l) : 0) +
                (l < layers.length - 1 ? countLayerCrossings(l, l + 1) : 0);
              const tmp = layers[l][i];
              layers[l][i] = layers[l][i + 1];
              layers[l][i + 1] = tmp;
              syncOrder(l);
              const after =
                (l > 0 ? countLayerCrossings(l - 1, l) : 0) +
                (l < layers.length - 1 ? countLayerCrossings(l, l + 1) : 0);
              if (after < before) {
                improved = true;
              } else {
                layers[l][i + 1] = layers[l][i];
                layers[l][i] = tmp;
                syncOrder(l);
              }
            }
          }
        }

        for (let sweep = 0; sweep < 4; sweep++) {
          for (let l = layers.length - 2; l >= 0; l--) {
            layers[l].sort((a, b) => {
              const score = (id) => {
                const succs = vOut.get(id) || [];
                if (!succs.length) return orderIndex.get(id) ?? 0;
                return succs.reduce((s, e) => s + (orderIndex.get(e.to) ?? 0), 0) / succs.length;
              };
              return score(a) - score(b);
            });
            syncOrder(l);
            localSwapRefine(l);
          }
          for (let l = 1; l < layers.length; l++) {
            layers[l].sort((a, b) => {
              const score = (id) => {
                const preds = vIn.get(id) || [];
                if (!preds.length) return orderIndex.get(id) ?? 0;
                return preds.reduce((s, e) => s + (orderIndex.get(e.from) ?? 0), 0) / preds.length;
              };
              return score(a) - score(b);
            });
            syncOrder(l);
            localSwapRefine(l);
          }
        }

        // 5. Measure compact single-tier node sizes.
        const dims = new Map();
        const CHAR_W = 7.6;
        const LINE_H = 18;
        for (const id of nodeIds) {
          const node = cfg.nodes[id];
          const info = getNodeDisplayInfo(node);
          const lines = info.lines;
          if (node.kind === "entry" || node.kind === "exit") {
            const w = Math.max(120, Math.min(320, lines[0].text.length * 7.2 + 34));
            dims.set(id, { w, h: 32, lines, spanText: "", hasJump: false, collapsible: false, expanded: false, isDummy: false });
          } else {
            const spanText = formatSpan(node.span);
            const hasJump = Boolean(node.metadata && node.metadata.defines && graphs.has(node.metadata.defines));
            const rightBadgeW = (spanText ? spanText.length * 6.4 + 14 : 0) + (hasJump ? 16 : 0);
            const firstLineW = lines[0].text.length * CHAR_W + rightBadgeW;
            const otherLinesW = lines.slice(1).reduce((m, s) => Math.max(m, s.text.length * CHAR_W), 0);
            const contentW = Math.max(firstLineW, otherLinesW);
            const maxW = info.expanded ? 860 : 480;
            const w = Math.max(140, Math.min(maxW, contentW + 28));
            const h = lines.length * LINE_H + 20;
            dims.set(id, { w, h, lines, spanText, hasJump, collapsible: info.collapsible, expanded: info.expanded, isDummy: false });
          }
        }
        for (const did of isDummy) {
          dims.set(did, { w: 26, h: 0, lines: [], spanText: "", hasJump: false, collapsible: false, expanded: false, isDummy: true });
        }

        const backCountByLayer = new Array(layers.length).fill(0);
        cfg.edges.forEach((e, idx) => {
          if (!backEdgeIndices.has(idx)) return;
          const sl = layer.get(e.source_id);
          if (sl !== undefined) backCountByLayer[sl]++;
        });

        // 6. Compute row Y coordinates and PAV-aligned X coordinates.
        const H_GAP = 42;
        const BASE_V_GAP = 58;
        const BACK_CHANNEL_STEP = 18;
        const PAD_X = 120;
        const PAD_Y = 48;

        const rowTop = new Array(layers.length);
        const rowBottom = new Array(layers.length);
        let curY = PAD_Y;
        for (let l = 0; l < layers.length; l++) {
          const rowH = Math.max(0, ...layers[l].map((id) => dims.get(id).h));
          rowTop[l] = curY;
          rowBottom[l] = curY + rowH;
          const extraGap = backCountByLayer[l] > 0 ? 20 + backCountByLayer[l] * BACK_CHANNEL_STEP + 20 : 0;
          curY += rowH + Math.max(BASE_V_GAP, extraGap);
        }

        const centerX = new Map();
        const layerWidths = layers.map((ids) =>
          ids.reduce((acc, id, i) => acc + dims.get(id).w + (i > 0 ? H_GAP : 0), 0)
        );
        const initialMaxW = Math.max(400, ...layerWidths);
        for (let l = 0; l < layers.length; l++) {
          let x = PAD_X + (initialMaxW - layerWidths[l]) / 2;
          for (const id of layers[l]) {
            const w = dims.get(id).w;
            centerX.set(id, x + w / 2);
            x += w + H_GAP;
          }
        }

        for (let iter = 0; iter < 4; iter++) {
          for (let l = 1; l < layers.length; l++) {
            const ids = layers[l];
            const widths = ids.map((id) => dims.get(id).w);
            const desired = ids.map((id) => {
              const preds = vIn.get(id) || [];
              if (!preds.length) return centerX.get(id);
              return preds.reduce((s, p) => s + centerX.get(p.from), 0) / preds.length;
            });
            const xs = packRow(desired, widths, H_GAP);
            ids.forEach((id, i) => centerX.set(id, xs[i] + widths[i] / 2));
          }
          for (let l = layers.length - 2; l >= 0; l--) {
            const ids = layers[l];
            const widths = ids.map((id) => dims.get(id).w);
            const desired = ids.map((id) => {
              const succs = vOut.get(id) || [];
              if (!succs.length) return centerX.get(id);
              return succs.reduce((s, e) => s + centerX.get(e.to), 0) / succs.length;
            });
            const xs = packRow(desired, widths, H_GAP);
            ids.forEach((id, i) => centerX.set(id, xs[i] + widths[i] / 2));
          }
        }

        let rawMinX = Infinity;
        let rawMaxX = -Infinity;
        for (let l = 0; l < layers.length; l++) {
          for (const id of layers[l]) {
            const w = dims.get(id).w;
            const left = centerX.get(id) - w / 2;
            rawMinX = Math.min(rawMinX, left);
            rawMaxX = Math.max(rawMaxX, left + w);
          }
        }
        const shiftX = isFinite(rawMinX) ? PAD_X - rawMinX : 0;

        const pos = new Map();
        for (let l = 0; l < layers.length; l++) {
          const rowH = rowBottom[l] - rowTop[l];
          for (const id of layers[l]) {
            const d = dims.get(id);
            const cx = centerX.get(id) + shiftX;
            const x = cx - d.w / 2;
            const y = d.isDummy ? rowTop[l] + rowH / 2 : rowTop[l] + (rowH - d.h) / 2;
            pos.set(id, {
              x,
              y,
              w: d.w,
              h: d.h,
              cx,
              cy: y + d.h / 2,
              layer: l,
              lines: d.lines,
              spanText: d.spanText,
              hasJump: d.hasJump,
              collapsible: d.collapsible,
              expanded: d.expanded,
              isDummy: d.isDummy,
            });
          }
        }

        return {
          pos,
          layer,
          layers,
          rowTop,
          rowBottom,
          backEdgeIndices,
          edgeChains,
          bounds: {
            width: Math.max(400, rawMaxX - rawMinX) + PAD_X * 2,
            height: curY + PAD_Y,
          },
        };
      }

      function roundedOrthogonalPath(pts, radius = 9) {
        if (pts.length < 2) return "";
        const clean = [pts[0]];
        for (let i = 1; i < pts.length; i++) {
          const prev = clean[clean.length - 1];
          if (Math.hypot(pts[i].x - prev.x, pts[i].y - prev.y) > 0.5) {
            clean.push(pts[i]);
          }
        }
        if (clean.length < 2) return "";
        let d = `M ${clean[0].x} ${clean[0].y}`;
        for (let i = 1; i < clean.length - 1; i++) {
          const p0 = clean[i - 1];
          const p1 = clean[i];
          const p2 = clean[i + 1];
          const dx1 = p1.x - p0.x;
          const dy1 = p1.y - p0.y;
          const len1 = Math.hypot(dx1, dy1);
          const dx2 = p2.x - p1.x;
          const dy2 = p2.y - p1.y;
          const len2 = Math.hypot(dx2, dy2);
          const r = Math.min(radius, len1 / 2, len2 / 2);
          const inX = p1.x - (dx1 / len1) * r;
          const inY = p1.y - (dy1 / len1) * r;
          const outX = p1.x + (dx2 / len2) * r;
          const outY = p1.y + (dy2 / len2) * r;
          d += ` L ${inX} ${inY} Q ${p1.x} ${p1.y} ${outX} ${outY}`;
        }
        const last = clean[clean.length - 1];
        d += ` L ${last.x} ${last.y}`;
        return d;
      }

      function rectsOverlap(a, b, pad = 4) {
        return !(
          a.x + a.w + pad <= b.x ||
          b.x + b.w + pad <= a.x ||
          a.y + a.h + pad <= b.y ||
          b.y + b.h + pad <= a.y
        );
      }

      function cubicPoint(p0, p1, p2, p3, t) {
        const mt = 1 - t;
        return {
          x: mt * mt * mt * p0.x + 3 * mt * mt * t * p1.x + 3 * mt * t * t * p2.x + t * t * t * p3.x,
          y: mt * mt * mt * p0.y + 3 * mt * mt * t * p1.y + 3 * mt * t * t * p2.y + t * t * t * p3.y,
        };
      }

      function getNodeDiffStyle(node) {
        const diff = node.metadata && node.metadata.diff;
        if (!diff) return null;
        if (diff.status === "added") {
          return { cls: "diff-added", stroke: "#48c78e", status: "added" };
        }
        if (diff.status === "removed") {
          return { cls: "diff-removed", stroke: "#e05d6d", status: "removed" };
        }
        if (diff.status === "modified") {
          if (diff.has_added && diff.has_removed) {
            return { cls: "diff-stripe-both", stroke: "#d4a259", status: "modified" };
          }
          if (diff.has_added) {
            return { cls: "diff-stripe-add", stroke: "#48c78e", status: "modified" };
          }
          if (diff.has_removed) {
            return { cls: "diff-stripe-remove", stroke: "#d49a57", status: "modified" };
          }
        }
        return { cls: null, stroke: null, status: "unchanged" };
      }

      function renderGraph() {
        const cfg = graphs.get(activeKey);
        if (!cfg) return;

        const isDiffGraph =
          Boolean(cfg.metadata && cfg.metadata.diff) ||
          Object.values(cfg.nodes).some((n) => Boolean(n.metadata && n.metadata.diff));

        if (isDiffGraph) {
          let added = 0, removed = 0, modified = 0;
          for (const n of Object.values(cfg.nodes)) {
            const st = n.metadata && n.metadata.diff && n.metadata.diff.status;
            if (st === "added") added++;
            else if (st === "removed") removed++;
            else if (st === "modified") modified++;
          }
          const parts = [];
          if (added) parts.push(`<span class="diff-stat-add">+${added}</span>`);
          if (removed) parts.push(`<span class="diff-stat-remove">-${removed}</span>`);
          if (modified) parts.push(`<span class="diff-stat-mod">~${modified}</span>`);
          if (!parts.length) parts.push(`<span>unchanged</span>`);
          scopeMeta.innerHTML = `<span class="diff-summary">${parts.join("")}</span>`;
        } else {
          scopeMeta.textContent = `${Object.keys(cfg.nodes).length} nodes · ${cfg.edges.length} edges`;
        }
        const layout = computeLayout(cfg);
        contentBounds = layout.bounds;

        viewport.innerHTML = "";
        const edgesGroup = svgEl("g", { class: "edges-layer" });
        const nodesGroup = svgEl("g", { class: "nodes-layer" });
        const labelsGroup = svgEl("g", { class: "labels-layer" });
        viewport.appendChild(edgesGroup);
        viewport.appendChild(nodesGroup);
        viewport.appendChild(labelsGroup);

        const realNodeBoxes = Object.keys(cfg.nodes).map((id) => {
          const p = layout.pos.get(id);
          return { x: p.x, y: p.y, w: p.w, h: p.h };
        });
        const minLeftX = Math.min(...realNodeBoxes.map((b) => b.x));

        // 1. Sort outgoing bottom ports & incoming top ports.
        const bottomOut = new Map();
        const topIn = new Map();

        cfg.edges.forEach((e, idx) => {
          if (!bottomOut.has(e.source_id)) bottomOut.set(e.source_id, []);
          bottomOut.get(e.source_id).push(idx);
          if (!layout.backEdgeIndices.has(idx)) {
            if (!topIn.has(e.target_id)) topIn.set(e.target_id, []);
            topIn.get(e.target_id).push(idx);
          }
        });

        for (const [, list] of bottomOut.entries()) {
          list.sort((a, b) => {
            const aBack = layout.backEdgeIndices.has(a);
            const bBack = layout.backEdgeIndices.has(b);
            if (aBack !== bBack) return aBack ? -1 : 1;
            if (aBack && bBack) {
              return layout.pos.get(cfg.edges[a].target_id).y - layout.pos.get(cfg.edges[b].target_id).y;
            }
            const chainA = layout.edgeChains.get(a);
            const chainB = layout.edgeChains.get(b);
            return layout.pos.get(chainA[1]).cx - layout.pos.get(chainB[1]).cx;
          });
        }

        for (const [, list] of topIn.entries()) {
          list.sort((a, b) => {
            const chainA = layout.edgeChains.get(a);
            const chainB = layout.edgeChains.get(b);
            return (
              layout.pos.get(chainA[chainA.length - 2]).cx -
              layout.pos.get(chainB[chainB.length - 2]).cx
            );
          });
        }

        // 2. Plan nested, crossing-free orthogonal routes for back-edges.
        const backEdges = [];
        cfg.edges.forEach((e, idx) => {
          if (!layout.backEdgeIndices.has(idx)) return;
          const s = layout.pos.get(e.source_id);
          const t = layout.pos.get(e.target_id);
          if (s && t) backEdges.push({ edge: e, idx, s, t });
        });

        const backBySrcLayer = new Map();
        for (const item of backEdges) {
          const sl = item.s.layer;
          if (!backBySrcLayer.has(sl)) backBySrcLayer.set(sl, []);
          backBySrcLayer.get(sl).push(item);
        }
        const BACK_CHANNEL_STEP = 18;
        for (const [sl, items] of backBySrcLayer.entries()) {
          items.sort((a, b) => a.s.cx - b.s.cx);
          items.forEach((item, k) => {
            item.channelY = layout.rowBottom[sl] + 18 + k * BACK_CHANNEL_STEP;
          });
        }

        backEdges.sort((a, b) => {
          const spanA = a.channelY - a.t.cy;
          const spanB = b.channelY - b.t.cy;
          if (Math.abs(spanA - spanB) > 1) return spanA - spanB;
          return a.channelY - b.channelY;
        });

        const verticalLanes = [];
        for (const item of backEdges) {
          const yMin = item.t.y - 12;
          const yMax = item.channelY + 12;
          let assigned = -1;
          for (let l = 0; l < verticalLanes.length; l++) {
            const conflict = verticalLanes[l].some(
              (seg) =>
                seg.targetId === item.edge.target_id ||
                !(yMax <= seg.yMin || yMin >= seg.yMax)
            );
            if (!conflict) {
              assigned = l;
              break;
            }
          }
          if (assigned === -1) {
            assigned = verticalLanes.length;
            verticalLanes.push([]);
          }
          verticalLanes[assigned].push({ yMin, yMax, targetId: item.edge.target_id });
          item.lane = assigned;
          item.laneX = minLeftX - 42 - assigned * 28;
        }

        const backByTarget = new Map();
        for (const item of backEdges) {
          const tid = item.edge.target_id;
          if (!backByTarget.has(tid)) backByTarget.set(tid, []);
          backByTarget.get(tid).push(item);
        }
        for (const [tid, items] of backByTarget.entries()) {
          items.sort((a, b) => b.lane - a.lane);
          const t = layout.pos.get(tid);
          const margin = Math.min(9, t.h * 0.22);
          const usableH = Math.max(6, t.h - margin * 2);
          items.forEach((item, k) => {
            item.targetY =
              items.length === 1
                ? t.y + t.h / 2
                : t.y + margin + (usableH * k) / (items.length - 1);
          });
        }

        const backPlanByIdx = new Map(backEdges.map((item) => [item.idx, item]));
        const placedLabels = [];

        function placePlainLabel(candidates, text, color, edgeGroup) {
          const w = Math.max(26, text.length * 6.3 + 10);
          const h = 16;
          let chosen = candidates[0];
          for (const pt of candidates) {
            const box = { x: pt.x - w / 2, y: pt.y - h / 2, w, h };
            const hitsLabel = placedLabels.some((b) => rectsOverlap(box, b, 4));
            const hitsNode = realNodeBoxes.some((b) => rectsOverlap(box, b, 3));
            if (!hitsLabel && !hitsNode) {
              chosen = pt;
              break;
            }
          }
          placedLabels.push({ x: chosen.x - w / 2, y: chosen.y - h / 2, w, h });

          const lg = svgEl("g", {
            class: "cfg-edge-label",
            "data-source": edgeGroup.getAttribute("data-source"),
            "data-target": edgeGroup.getAttribute("data-target"),
          });
          // Clean background-colored halo (no border pill) so plain text stays crisp over lines.
          lg.appendChild(
            svgEl("rect", {
              class: "edge-label-halo",
              x: chosen.x - w / 2,
              y: chosen.y - h / 2,
              width: w,
              height: h,
              rx: 3,
            })
          );
          const txt = svgEl("text", {
            class: "edge-label-text",
            x: chosen.x,
            y: chosen.y,
            fill: color,
          });
          txt.textContent = text;
          lg.appendChild(txt);
          labelsGroup.appendChild(lg);
        }

        // 3. Render edges.
        cfg.edges.forEach((edge, idx) => {
          const s = layout.pos.get(edge.source_id);
          const t = layout.pos.get(edge.target_id);
          if (!s || !t) return;

          const style = EDGE_STYLES[edge.kind] || EDGE_STYLES.fallthrough;
          const g = svgEl("g", {
            class: "cfg-edge",
            "data-source": edge.source_id,
            "data-target": edge.target_id,
          });

          const outList = bottomOut.get(edge.source_id) || [idx];
          const outSlot = outList.indexOf(idx);
          const sx = s.x + (s.w * (outSlot + 1)) / (outList.length + 1);
          const sy = s.y + s.h;

          let d = "";
          let labelCandidates = [];

          if (layout.backEdgeIndices.has(idx)) {
            const plan = backPlanByIdx.get(idx);
            const pts = [
              { x: sx, y: sy },
              { x: sx, y: plan.channelY },
              { x: plan.laneX, y: plan.channelY },
              { x: plan.laneX, y: plan.targetY },
              { x: t.x, y: plan.targetY },
            ];
            d = roundedOrthogonalPath(pts, 9);

            const midY = (plan.channelY + plan.targetY) / 2;
            labelCandidates = [
              { x: plan.laneX, y: midY },
              { x: plan.laneX, y: midY - 26 },
              { x: plan.laneX, y: midY + 26 },
              { x: plan.laneX, y: midY - 52 },
              { x: plan.laneX, y: midY + 52 },
              { x: (sx + plan.laneX) / 2, y: plan.channelY },
            ];
          } else {
            const inList = topIn.get(edge.target_id) || [idx];
            const inSlot = inList.indexOf(idx);
            const txp = t.x + (t.w * (inSlot + 1)) / (inList.length + 1);
            const typ = t.y;

            const chain = layout.edgeChains.get(idx) || [edge.source_id, edge.target_id];
            if (chain.length === 2) {
              const dy = Math.max(26, (typ - sy) * 0.48);
              const p0 = { x: sx, y: sy };
              const p1 = { x: sx, y: sy + dy };
              const p2 = { x: txp, y: typ - dy };
              const p3 = { x: txp, y: typ };
              d = `M ${p0.x} ${p0.y} C ${p1.x} ${p1.y}, ${p2.x} ${p2.y}, ${p3.x} ${p3.y}`;
              labelCandidates = [
                cubicPoint(p0, p1, p2, p3, 0.4),
                cubicPoint(p0, p1, p2, p3, 0.52),
                cubicPoint(p0, p1, p2, p3, 0.28),
                cubicPoint(p0, p1, p2, p3, 0.65),
              ];
            } else {
              let curX = sx;
              let curY = sy;
              d = `M ${curX} ${curY}`;
              let firstSegPts = null;

              for (let i = 1; i < chain.length - 1; i++) {
                const dp = layout.pos.get(chain[i]);
                const topY = layout.rowTop[dp.layer];
                const botY = layout.rowBottom[dp.layer];
                const dy = Math.max(18, (topY - curY) * 0.5);
                const p0 = { x: curX, y: curY };
                const p1 = { x: curX, y: curY + dy };
                const p2 = { x: dp.cx, y: topY - dy };
                const p3 = { x: dp.cx, y: topY };
                if (!firstSegPts) firstSegPts = [p0, p1, p2, p3];
                d += ` C ${p1.x} ${p1.y}, ${p2.x} ${p2.y}, ${p3.x} ${p3.y}`;
                if (botY > topY) d += ` L ${dp.cx} ${botY}`;
                curX = dp.cx;
                curY = botY;
              }

              const lastDy = Math.max(18, (typ - curY) * 0.5);
              d += ` C ${curX} ${curY + lastDy}, ${txp} ${typ - lastDy}, ${txp} ${typ}`;

              const [p0, p1, p2, p3] = firstSegPts;
              labelCandidates = [
                cubicPoint(p0, p1, p2, p3, 0.44),
                cubicPoint(p0, p1, p2, p3, 0.58),
                cubicPoint(p0, p1, p2, p3, 0.28),
              ];
            }
          }

          let edgeColor = style.color;
          let markerKey = edge.kind in EDGE_STYLES ? edge.kind : "fallthrough";
          let dash = style.dash;

          if (edge.diff === "added") {
            edgeColor = "#58b88a";
            markerKey = "diff-added";
            g.setAttribute("class", "cfg-edge diff-added");
          } else if (edge.diff === "removed") {
            edgeColor = "#db6b75";
            markerKey = "diff-removed";
            dash = dash || "4,3";
            g.setAttribute("class", "cfg-edge diff-removed");
          } else if (isDiffGraph && edge.diff === "unchanged") {
            g.setAttribute("class", "cfg-edge diff-unchanged");
          }

          const pathAttrs = {
            d,
            stroke: edgeColor,
            "marker-end": `url(#arrow-${markerKey})`,
          };
          if (dash) pathAttrs["stroke-dasharray"] = dash;
          g.appendChild(svgEl("path", pathAttrs));
          edgesGroup.appendChild(g);

          const labelText = formatEdgeLabel(edge);
          if (labelText && labelCandidates.length) {
            placePlainLabel(labelCandidates, labelText, edgeColor, g);
          }
        });

        // 4. Render clean single-tier nodes (no header bars, no shadows).
        for (const [id, node] of Object.entries(cfg.nodes)) {
          const p = layout.pos.get(id);
          if (!p) continue;

          const diffStyle = getNodeDiffStyle(node);
          const stroke = (diffStyle && diffStyle.stroke) || NODE_STROKES[node.kind] || NODE_STROKES.block;
          const diffCls = diffStyle && diffStyle.cls;
          const isPill = node.kind === "entry" || node.kind === "exit";
          const canReveal = Boolean(vscodeApi && node.span && (!diffStyle || diffStyle.status !== "removed"));
          const classes = ["cfg-node"];
          if (isPill) classes.push("pill");
          if (p.hasJump || p.collapsible || canReveal) classes.push("clickable");
          if (diffCls) {
            classes.push("diff-styled", diffCls);
          }
          if (isDiffGraph && !isPill && diffStyle && diffStyle.status === "unchanged") {
            classes.push("diff-unchanged");
          }

          const g = svgEl("g", {
            class: classes.join(" "),
            "data-id": id,
            transform: `translate(${p.x}, ${p.y})`,
          });

          if (isPill) {
            g.appendChild(
              svgEl("rect", {
                class: "node-box",
                x: 0,
                y: 0,
                width: p.w,
                height: p.h,
                rx: p.h / 2,
                stroke,
              })
            );
            const label = svgEl("text", {
              class: "node-pill-label",
              x: p.w / 2,
              y: p.h / 2 + 4,
              "text-anchor": "middle",
            });
            label.textContent = p.lines[0].text;
            g.appendChild(label);
          } else {
            g.appendChild(
              svgEl("rect", {
                class: "node-box",
                x: 0,
                y: 0,
                width: p.w,
                height: p.h,
                rx: 7,
                stroke,
              })
            );

            p.lines.forEach((entry, i) => {
              let lineClass = "node-code";
              if (entry.op === "add") lineClass += " diff-line-add";
              else if (entry.op === "remove") lineClass += " diff-line-remove";
              else if (entry.op === "muted") lineClass += " diff-line-muted";
              const t = svgEl("text", {
                class: lineClass,
                x: 13,
                y: 23 + i * 18,
              });
              t.textContent = entry.text;
              g.appendChild(t);
            });

            if (p.spanText) {
              const lineTxt = svgEl("text", {
                class: "node-line",
                x: p.w - (p.hasJump ? 24 : 10),
                y: 22,
                "text-anchor": "end",
              });
              lineTxt.textContent = p.spanText;
              g.appendChild(lineTxt);
            }

            if (p.hasJump) {
              const titleEl = svgEl("title");
              titleEl.textContent = `Open ${node.metadata.defines}`;
              g.appendChild(titleEl);

              const jump = svgEl("text", {
                class: "jump-icon",
                x: p.w - 10,
                y: 22,
                "text-anchor": "end",
              });
              jump.textContent = "↗";
              g.appendChild(jump);

              g.addEventListener("click", (ev) => {
                ev.stopPropagation();
                selectGraph(node.metadata.defines);
              });
            } else if (canReveal) {
              g.addEventListener("click", (ev) => {
                ev.stopPropagation();
                vscodeApi.postMessage({
                  type: "revealLine",
                  startLine: node.span.start_line,
                  endLine: node.span.end_line,
                });
              });
            }
            if (p.collapsible) {
              const titleEl = svgEl("title");
              titleEl.textContent = p.expanded ? "Double-click to collapse" : "Double-click to expand";
              g.appendChild(titleEl);

              g.addEventListener("dblclick", (ev) => {
                ev.stopPropagation();
                const key = expandKey(id);
                if (expandedNodes.has(key)) {
                  expandedNodes.delete(key);
                } else {
                  expandedNodes.add(key);
                }
                renderGraph();
                updateViewBox();
              });
            }
          }

          g.addEventListener("mouseenter", () => highlightNode(id));
          g.addEventListener("mouseleave", () => clearHighlight());
          nodesGroup.appendChild(g);
        }
      }

      function formatEdgeLabel(edge) {
        if (edge.kind === "fallthrough" || edge.kind === "loop_back" || edge.kind === "return") {
          return "";
        }
        if (edge.label) return edge.label;
        return edge.kind.replace("_", " ");
      }

      function highlightNode(nodeId) {
        viewport.querySelectorAll(".cfg-edge, .cfg-edge-label").forEach((el) => {
          const connected =
            el.getAttribute("data-source") === nodeId ||
            el.getAttribute("data-target") === nodeId;
          el.classList.toggle("highlighted", connected);
          el.classList.toggle("dimmed", !connected);
        });
      }

      function clearHighlight() {
        viewport.querySelectorAll(".cfg-edge, .cfg-edge-label").forEach((el) => {
          el.classList.remove("highlighted", "dimmed");
        });
      }

      // Pan & zoom via SVG viewBox + opaque background rect (no compositor trails).
      let rafPending = false;
      function updateViewBox() {
        const rect = canvasWrap.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const vx = -tx / scale;
        const vy = -ty / scale;
        const vw = rect.width / scale;
        const vh = rect.height / scale;
        svg.setAttribute("viewBox", `${vx} ${vy} ${vw} ${vh}`);
        bgRect.setAttribute("x", String(vx));
        bgRect.setAttribute("y", String(vy));
        bgRect.setAttribute("width", String(vw));
        bgRect.setAttribute("height", String(vh));
      }

      function applyTransform(immediate = false) {
        if (immediate) {
          rafPending = false;
          updateViewBox();
          return;
        }
        if (rafPending) return;
        rafPending = true;
        requestAnimationFrame(() => {
          rafPending = false;
          updateViewBox();
        });
      }

      function fitToView() {
        const rect = canvasWrap.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const pad = 40;
        let bx = 0, by = 0, bw = contentBounds.width, bh = contentBounds.height;
        try {
          const bbox = viewport.getBBox();
          if (bbox.width > 0 && bbox.height > 0) {
            bx = bbox.x;
            by = bbox.y;
            bw = bbox.width;
            bh = bbox.height;
          }
        } catch (_) {}
        const sx = (rect.width - pad * 2) / bw;
        const sy = (rect.height - pad * 2) / bh;
        scale = Math.max(0.15, Math.min(1.15, Math.min(sx, sy)));
        tx = (rect.width - bw * scale) / 2 - bx * scale;
        ty = Math.max(pad, (rect.height - bh * scale) / 2) - by * scale;
        applyTransform(true);
      }

      function zoomBy(factor, cx, cy) {
        const rect = canvasWrap.getBoundingClientRect();
        const px = cx !== undefined ? cx - rect.left : rect.width / 2;
        const py = cy !== undefined ? cy - rect.top : rect.height / 2;
        const nextScale = Math.max(0.15, Math.min(3, scale * factor));
        const ratio = nextScale / scale;
        tx = px - (px - tx) * ratio;
        ty = py - (py - ty) * ratio;
        scale = nextScale;
        applyTransform();
      }

      function selectGraph(key) {
        if (!graphs.has(key)) return;
        activeKey = key;
        if (vscodeApi) vscodeApi.setState({ activeKey: key });
        scopeSelect.value = key;
        renderGraph();
        fitToView();
      }

      // Wire events.
      let isDragging = false;
      let dragStartX = 0;
      let dragStartY = 0;

      canvasWrap.addEventListener("mousedown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        isDragging = true;
        dragStartX = e.clientX - tx;
        dragStartY = e.clientY - ty;
        canvasWrap.classList.add("dragging");
      });

      window.addEventListener("mousemove", (e) => {
        if (!isDragging) return;
        tx = e.clientX - dragStartX;
        ty = e.clientY - dragStartY;
        applyTransform();
      });

      window.addEventListener("mouseup", () => {
        isDragging = false;
        canvasWrap.classList.remove("dragging");
      });

      canvasWrap.addEventListener(
        "wheel",
        (e) => {
          e.preventDefault();
          const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
          zoomBy(factor, e.clientX, e.clientY);
        },
        { passive: false }
      );

      canvasWrap.addEventListener("dblclick", fitToView);
      scopeSelect.addEventListener("change", () => selectGraph(scopeSelect.value));

      window.addEventListener("resize", updateViewBox);
      if (typeof ResizeObserver !== "undefined") {
        new ResizeObserver(() => updateViewBox()).observe(canvasWrap);
      }

      // Initialize.
      initMarkers();
      initScopeSelect();
      renderGraph();
      fitToView();
    })();
  </script>
</body>
</html>
"""
