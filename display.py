"""HTML flowchart visualizer for Control Flow Graphs (CFGs).

Generates a standalone, zero-dependency HTML file containing an interactive
SVG flowchart viewer with pan/zoom, multi-scope navigation, node inspection,
and support for alternative node views (e.g. code snippets vs. LLM summaries).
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
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__TITLE__</title>
  <style>
    :root {
      --bg: #0f1117;
      --bg-panel: #161922;
      --bg-elevated: #1e2230;
      --bg-hover: #262b3d;
      --border: #2a3044;
      --text: #e6e9f2;
      --text-muted: #8b93a7;
      --grid-dot: #232838;
      --accent: #6366f1;
      --node-bg: #1a1e2b;
      --node-header-bg: #222738;
      --shadow: rgba(0, 0, 0, 0.45);
      --code-font: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --ui-font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }

    html[data-theme="light"] {
      --bg: #f4f6fa;
      --bg-panel: #ffffff;
      --bg-elevated: #f0f2f7;
      --bg-hover: #e5e9f2;
      --border: #d5dce8;
      --text: #161b26;
      --text-muted: #5a647a;
      --grid-dot: #cfd6e4;
      --accent: #4f46e5;
      --node-bg: #ffffff;
      --node-header-bg: #f1f4f9;
      --shadow: rgba(15, 23, 42, 0.12);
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
    }

    /* Top toolbar */
    header {
      height: 52px;
      background: var(--bg-panel);
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      gap: 12px;
      flex-shrink: 0;
      z-index: 10;
    }

    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }

    .brand h1 {
      font-size: 14px;
      font-weight: 600;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .stats-pill {
      font-size: 12px;
      color: var(--text-muted);
      background: var(--bg-elevated);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 2px 10px;
      white-space: nowrap;
    }

    .controls {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }

    .btn-group {
      display: inline-flex;
      background: var(--bg-elevated);
      border: 1px solid var(--border);
      border-radius: 7px;
      overflow: hidden;
    }

    button {
      font-family: var(--ui-font);
      font-size: 12px;
      color: var(--text);
      background: transparent;
      border: none;
      padding: 6px 10px;
      cursor: pointer;
      transition: background 0.12s ease;
    }

    button:hover { background: var(--bg-hover); }
    button.active {
      background: var(--accent);
      color: #ffffff;
      font-weight: 500;
    }

    .btn-single {
      background: var(--bg-elevated);
      border: 1px solid var(--border);
      border-radius: 7px;
    }

    /* Main layout */
    .workspace {
      flex: 1;
      display: flex;
      min-height: 0;
      position: relative;
    }

    /* Left sidebar */
    aside.sidebar {
      width: 248px;
      background: var(--bg-panel);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      flex-shrink: 0;
      min-height: 0;
    }

    .sidebar-section {
      padding: 12px;
      border-bottom: 1px solid var(--border);
    }

    .sidebar-title {
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-muted);
      margin-bottom: 8px;
    }

    .search-input {
      width: 100%;
      padding: 6px 10px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg-elevated);
      color: var(--text);
      font-size: 12px;
      outline: none;
    }

    .search-input:focus { border-color: var(--accent); }

    .graph-list {
      flex: 1;
      overflow-y: auto;
      padding: 6px;
    }

    .graph-item {
      width: 100%;
      text-align: left;
      padding: 8px 10px;
      border-radius: 6px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 2px;
    }

    .graph-item .name {
      font-family: var(--code-font);
      font-size: 12px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .graph-item .count {
      font-size: 11px;
      color: var(--text-muted);
      flex-shrink: 0;
    }

    .graph-item.active .count { color: rgba(255, 255, 255, 0.85); }

    .legend {
      padding: 12px;
      border-top: 1px solid var(--border);
      font-size: 11px;
      color: var(--text-muted);
      max-height: 210px;
      overflow-y: auto;
    }

    .legend-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px 10px;
    }

    .legend-item {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .swatch {
      width: 10px;
      height: 10px;
      border-radius: 3px;
      flex-shrink: 0;
    }

    /* Canvas */
    .canvas-wrap {
      flex: 1;
      position: relative;
      overflow: hidden;
      background-color: var(--bg);
      cursor: grab;
    }

    .canvas-wrap.dragging { cursor: grabbing; }

    svg#graph-svg {
      width: 100%;
      height: 100%;
      display: block;
      background-color: var(--bg);
      user-select: none;
    }

    /* SVG Graph elements */
    .cfg-node { cursor: pointer; }
    .cfg-node .node-shadow {
      fill: var(--shadow);
      opacity: 0.45;
      pointer-events: none;
    }
    .cfg-node .node-box {
      fill: var(--node-bg);
      stroke-width: 1.75;
    }
    .cfg-node:hover .node-box { stroke-width: 2.5; }
    .cfg-node.selected .node-box { stroke-width: 3; }

    .cfg-node .node-header { fill: var(--node-header-bg); }
    .cfg-node .node-kind {
      font-family: var(--ui-font);
      font-size: 10px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
    }
    .cfg-node .node-line {
      font-family: var(--code-font);
      font-size: 10px;
      fill: var(--text-muted);
    }
    .cfg-node .node-code {
      font-family: var(--code-font);
      font-size: 12px;
      fill: var(--text);
      white-space: pre;
    }
    .cfg-node .node-pill-label {
      font-family: var(--ui-font);
      font-size: 12px;
      font-weight: 600;
      fill: var(--text);
    }
    .cfg-node .jump-link {
      font-family: var(--ui-font);
      font-size: 10px;
      font-weight: 600;
      fill: var(--accent);
    }

    .cfg-edge path {
      fill: none;
      stroke-width: 1.8;
      opacity: 0.85;
      transition: opacity 0.12s ease, stroke-width 0.12s ease;
    }
    .cfg-edge.dimmed path { opacity: 0.18; }
    .cfg-edge.highlighted path {
      opacity: 1;
      stroke-width: 2.8;
    }
    .cfg-edge-label { transition: opacity 0.12s ease; }
    .cfg-edge-label.dimmed { opacity: 0.18; }

    .edge-label-bg {
      fill: var(--bg-panel);
      stroke-width: 1;
    }
    .edge-label-text {
      font-family: var(--ui-font);
      font-size: 10px;
      font-weight: 600;
      text-anchor: middle;
      dominant-baseline: central;
    }

    /* Right inspector panel */
    aside.inspector {
      width: 300px;
      background: var(--bg-panel);
      border-left: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      flex-shrink: 0;
      overflow-y: auto;
      padding: 14px;
      gap: 14px;
    }

    aside.inspector.hidden { display: none; }

    .inspector-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }

    .inspector-header h2 {
      font-size: 13px;
      font-family: var(--code-font);
    }

    .meta-row {
      display: flex;
      justify-content: space-between;
      font-size: 12px;
      padding: 4px 0;
      border-bottom: 1px solid var(--border);
    }

    .meta-row .k { color: var(--text-muted); }

    .code-preview {
      font-family: var(--code-font);
      font-size: 12px;
      line-height: 1.45;
      background: var(--bg-elevated);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px;
      overflow-x: auto;
      white-space: pre;
    }

    .edge-link-list {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }

    .edge-link {
      text-align: left;
      padding: 6px 8px;
      border-radius: 6px;
      background: var(--bg-elevated);
      border: 1px solid var(--border);
      font-family: var(--code-font);
      font-size: 11px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
    }

    .edge-link:hover { border-color: var(--accent); }

    .jump-btn {
      width: 100%;
      padding: 8px 10px;
      border-radius: 6px;
      background: var(--accent);
      color: #ffffff;
      font-weight: 500;
    }

    .jump-btn:hover { opacity: 0.92; background: var(--accent); }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1 id="page-title">__TITLE__</h1>
      <span class="stats-pill" id="graph-stats"></span>
    </div>
    <div class="controls">
      <div class="btn-group" title="Node display mode">
        <button id="mode-code" class="active">Code</button>
        <button id="mode-summary">Summary</button>
      </div>
      <div class="btn-group">
        <button id="zoom-out" title="Zoom out">−</button>
        <button id="zoom-reset" title="Reset zoom">100%</button>
        <button id="zoom-in" title="Zoom in">+</button>
        <button id="zoom-fit" title="Fit to screen">Fit</button>
      </div>
      <button id="theme-toggle" class="btn-single" title="Toggle light/dark theme">Light</button>
    </div>
  </header>

  <div class="workspace">
    <aside class="sidebar">
      <div class="sidebar-section">
        <div class="sidebar-title">Scopes</div>
        <input type="text" id="scope-search" class="search-input" placeholder="Filter functions..." />
      </div>
      <div class="graph-list" id="graph-list"></div>
      <div class="legend">
        <div class="sidebar-title">Legend</div>
        <div class="legend-grid" id="legend-grid"></div>
      </div>
    </aside>

    <div class="canvas-wrap" id="canvas-wrap">
      <svg id="graph-svg" preserveAspectRatio="none">
        <defs>
          <pattern id="bg-grid" width="20" height="20" patternUnits="userSpaceOnUse">
            <rect width="20" height="20" fill="var(--bg)" />
            <circle cx="1" cy="1" r="1" fill="var(--grid-dot)" />
          </pattern>
        </defs>
        <defs id="svg-defs"></defs>
        <rect id="bg-rect" x="0" y="0" width="100%" height="100%" fill="url(#bg-grid)" pointer-events="none" />
        <g id="viewport"></g>
      </svg>
    </div>

    <aside class="inspector hidden" id="inspector"></aside>
  </div>

  <script type="application/json" id="cfg-data">__CFG_DATA__</script>
  <script>
    (function () {
      const program = JSON.parse(document.getElementById("cfg-data").textContent);

      const NODE_COLORS = {
        entry:   "#10b981",
        exit:    "#64748b",
        block:   "#64748b",
        branch:  "#f59e0b",
        loop:    "#8b5cf6",
        try:     "#06b6d4",
        except:  "#f97316",
        finally: "#0ea5e9",
        return:  "#10b981",
        raise:   "#ef4444",
      };

      const EDGE_STYLES = {
        fallthrough: { color: "#7c869e", dash: "" },
        true:        { color: "#22c55e", dash: "" },
        false:       { color: "#f43f5e", dash: "" },
        case:        { color: "#38bdf8", dash: "" },
        loop_body:   { color: "#818cf8", dash: "" },
        loop_back:   { color: "#a78bfa", dash: "6,4" },
        loop_exit:   { color: "#2dd4bf", dash: "" },
        break:       { color: "#f59e0b", dash: "6,4" },
        continue:    { color: "#38bdf8", dash: "5,4" },
        exception:   { color: "#ef4444", dash: "5,3" },
        return:      { color: "#10b981", dash: "" },
      };

      // Build ordered map of all graphs.
      const graphs = new Map();
      graphs.set(program.module_cfg.qualname, program.module_cfg);
      for (const [qualname, cfg] of Object.entries(program.functions || {})) {
        graphs.set(qualname, cfg);
      }

      // Default to first function if module only defines functions, else module.
      const allKeys = Array.from(graphs.keys());
      let activeKey = allKeys.length > 1 ? allKeys[1] : allKeys[0];
      let viewMode = "code"; // "code" | "summary"
      let selectedNodeId = null;

      // Viewport transform state.
      let scale = 1;
      let tx = 0;
      let ty = 0;
      let contentBounds = { width: 800, height: 600 };

      const svg = document.getElementById("graph-svg");
      const defs = document.getElementById("svg-defs");
      const bgRect = document.getElementById("bg-rect");
      const viewport = document.getElementById("viewport");
      const canvasWrap = document.getElementById("canvas-wrap");
      const graphListEl = document.getElementById("graph-list");
      const statsEl = document.getElementById("graph-stats");
      const inspectorEl = document.getElementById("inspector");
      const searchInput = document.getElementById("scope-search");
      const zoomResetBtn = document.getElementById("zoom-reset");

      // Populate SVG arrow markers per edge kind.
      function initMarkers() {
        defs.innerHTML = "";
        for (const [kind, style] of Object.entries(EDGE_STYLES)) {
          const marker = svgEl("marker", {
            id: `arrow-${kind}`,
            viewBox: "0 0 10 10",
            refX: "8.5",
            refY: "5",
            markerWidth: "6.5",
            markerHeight: "6.5",
            orient: "auto-start-reverse",
          });
          marker.appendChild(
            svgEl("path", { d: "M 0 1 L 9 5 L 0 9 z", fill: style.color })
          );
          defs.appendChild(marker);
        }
      }

      function initLegend() {
        const legendGrid = document.getElementById("legend-grid");
        const items = [
          ["Branch", NODE_COLORS.branch],
          ["Loop", NODE_COLORS.loop],
          ["Block", NODE_COLORS.block],
          ["Return", NODE_COLORS.return],
          ["Try / Finally", NODE_COLORS.try],
          ["Except", NODE_COLORS.except],
          ["Raise / Exc", NODE_COLORS.raise],
          ["True edge", EDGE_STYLES.true.color],
          ["False edge", EDGE_STYLES.false.color],
          ["Loop back", EDGE_STYLES.loop_back.color],
        ];
        legendGrid.innerHTML = items
          .map(
            ([label, color]) =>
              `<div class="legend-item"><span class="swatch" style="background:${color}"></span><span>${label}</span></div>`
          )
          .join("");
      }

      function svgEl(tag, attrs = {}) {
        const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
        for (const [k, v] of Object.entries(attrs)) {
          el.setAttribute(k, String(v));
        }
        return el;
      }

      function renderSidebar(filter = "") {
        const q = filter.trim().toLowerCase();
        graphListEl.innerHTML = "";
        for (const [key, cfg] of graphs.entries()) {
          if (q && !key.toLowerCase().includes(q)) continue;
          const btn = document.createElement("button");
          btn.className = "graph-item" + (key === activeKey ? " active" : "");
          const nCount = Object.keys(cfg.nodes).length;
          btn.innerHTML = `<span class="name" title="${escapeHtml(key)}">${escapeHtml(key)}</span><span class="count">${nCount}n</span>`;
          btn.addEventListener("click", () => selectGraph(key));
          graphListEl.appendChild(btn);
        }
      }

      function escapeHtml(str) {
        return String(str)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
      }

      function getNodeDisplayLines(node) {
        if (node.kind === "entry" || node.kind === "exit") {
          return [node.label || node.kind.toUpperCase()];
        }
        if (viewMode === "summary") {
          const summary = node.metadata && node.metadata.summary;
          if (summary) return wrapText(String(summary), 44);
          return wrapText(node.label || node.source_snippet || node.id, 44);
        }
        const raw = node.source_snippet || node.label || node.id;
        return raw.split("\n").map((line) => (line.length > 60 ? line.slice(0, 57) + "..." : line));
      }

      function wrapText(text, maxLen) {
        const out = [];
        for (const paragraph of text.split("\n")) {
          if (paragraph.length <= maxLen) {
            out.push(paragraph);
            continue;
          }
          const words = paragraph.split(/\s+/);
          let cur = "";
          for (const w of words) {
            if (!cur) cur = w;
            else if (cur.length + 1 + w.length <= maxLen) cur += " " + w;
            else { out.push(cur); cur = w; }
          }
          if (cur) out.push(cur);
        }
        return out.length ? out : [""];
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

        // Initial top-down pass with semantic branch bias.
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
                // Revert swap
                layers[l][i + 1] = layers[l][i];
                layers[l][i] = tmp;
                syncOrder(l);
              }
            }
          }
        }

        for (let sweep = 0; sweep < 4; sweep++) {
          // Bottom-up sweep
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
          // Top-down sweep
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

        // 5. Measure node sizes (including narrow virtual corridors for dummy nodes).
        const dims = new Map();
        const CHAR_W = 7.4;
        const LINE_H = 17;
        for (const id of nodeIds) {
          const node = cfg.nodes[id];
          const lines = getNodeDisplayLines(node);
          const maxChars = Math.max(...lines.map((s) => s.length), 8);
          if (node.kind === "entry" || node.kind === "exit") {
            const w = Math.max(130, Math.min(340, maxChars * 7.8 + 36));
            dims.set(id, { w, h: 36, lines, isDummy: false });
          } else {
            const hasJump = Boolean(node.metadata && node.metadata.defines && graphs.has(node.metadata.defines));
            const headerH = 24;
            const bodyH = lines.length * LINE_H + 16 + (hasJump ? 18 : 0);
            const w = Math.max(165, Math.min(470, maxChars * CHAR_W + 30));
            dims.set(id, { w, h: headerH + bodyH, lines, hasJump, isDummy: false });
          }
        }
        for (const did of isDummy) {
          dims.set(did, { w: 26, h: 0, lines: [], isDummy: true });
        }

        // Count back-edges exiting below each layer to reserve vertical channel space.
        const backCountByLayer = new Array(layers.length).fill(0);
        cfg.edges.forEach((e, idx) => {
          if (!backEdgeIndices.has(idx)) return;
          const sl = layer.get(e.source_id);
          if (sl !== undefined) backCountByLayer[sl]++;
        });

        // 6. Compute row Y coordinates and PAV-aligned X coordinates.
        const H_GAP = 44;
        const BASE_V_GAP = 64;
        const BACK_CHANNEL_STEP = 18;
        const PAD_X = 120;
        const PAD_Y = 50;

        const rowTop = new Array(layers.length);
        const rowBottom = new Array(layers.length);
        let curY = PAD_Y;
        for (let l = 0; l < layers.length; l++) {
          const rowH = Math.max(0, ...layers[l].map((id) => dims.get(id).h));
          rowTop[l] = curY;
          rowBottom[l] = curY + rowH;
          const extraGap = backCountByLayer[l] > 0 ? 22 + backCountByLayer[l] * BACK_CHANNEL_STEP + 20 : 0;
          curY += rowH + Math.max(BASE_V_GAP, extraGap);
        }

        // Initial centered X positions per layer.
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

        // Refine X positions with alternating top-down / bottom-up PAV alignment.
        for (let iter = 0; iter < 4; iter++) {
          // Top-down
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
          // Bottom-up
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

        // Normalize X so leftmost element starts at PAD_X.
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
              hasJump: d.hasJump,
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

      // Build an SVG path string for a polyline with rounded corners.
      function roundedOrthogonalPath(pts, radius = 10) {
        if (pts.length < 2) return "";
        // Remove consecutive duplicate points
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

      function renderGraph() {
        const cfg = graphs.get(activeKey);
        if (!cfg) return;

        statsEl.textContent = `${cfg.qualname} · ${Object.keys(cfg.nodes).length} nodes · ${cfg.edges.length} edges`;
        const layout = computeLayout(cfg);
        contentBounds = layout.bounds;

        viewport.innerHTML = "";
        const edgesGroup = svgEl("g", { class: "edges-layer" });
        const labelsGroup = svgEl("g", { class: "labels-layer" });
        const nodesGroup = svgEl("g", { class: "nodes-layer" });
        viewport.appendChild(edgesGroup);
        viewport.appendChild(nodesGroup);
        viewport.appendChild(labelsGroup);

        const realNodeBoxes = Object.keys(cfg.nodes).map((id) => {
          const p = layout.pos.get(id);
          return { x: p.x, y: p.y, w: p.w, h: p.h };
        });
        const minLeftX = Math.min(...realNodeBoxes.map((b) => b.x));

        // 1. Sort outgoing bottom ports & incoming top ports to avoid crossings near nodes.
        // Back-edges also exit from the bottom (leftmost slots) so they never cut through sibling boxes.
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

        for (const [src, list] of bottomOut.entries()) {
          list.sort((a, b) => {
            const aBack = layout.backEdgeIndices.has(a);
            const bBack = layout.backEdgeIndices.has(b);
            if (aBack !== bBack) return aBack ? -1 : 1; // Back-edges go left, so take leftmost bottom slots
            if (aBack && bBack) {
              return layout.pos.get(cfg.edges[a].target_id).y - layout.pos.get(cfg.edges[b].target_id).y;
            }
            const chainA = layout.edgeChains.get(a);
            const chainB = layout.edgeChains.get(b);
            const nextA = layout.pos.get(chainA[1]).cx;
            const nextB = layout.pos.get(chainB[1]).cx;
            return nextA - nextB;
          });
        }

        for (const [tgt, list] of topIn.entries()) {
          list.sort((a, b) => {
            const chainA = layout.edgeChains.get(a);
            const chainB = layout.edgeChains.get(b);
            const prevA = layout.pos.get(chainA[chainA.length - 2]).cx;
            const prevB = layout.pos.get(chainB[chainB.length - 2]).cx;
            return prevA - prevB;
          });
        }

        // 2. Plan nested, crossing-free orthogonal routes for all back-edges.
        const backEdges = [];
        cfg.edges.forEach((e, idx) => {
          if (!layout.backEdgeIndices.has(idx)) return;
          const s = layout.pos.get(e.source_id);
          const t = layout.pos.get(e.target_id);
          if (s && t) backEdges.push({ edge: e, idx, s, t });
        });

        // Assign per-layer horizontal exit channels below each source layer.
        // Leftmost source gets the topmost channel so rightward sources pass cleanly underneath.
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

        // Assign nested outer-left vertical lanes.
        // Shorter spans / shallower sources get innermost lanes so deeper sources enclose them cleanly.
        backEdges.sort((a, b) => {
          const spanA = a.channelY - a.t.cy;
          const spanB = b.channelY - b.t.cy;
          if (Math.abs(spanA - spanB) > 1) return spanA - spanB;
          return a.channelY - b.channelY;
        });

        const verticalLanes = []; // Array of [{ yMin, yMax, targetId }]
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
          item.laneX = minLeftX - 42 - assigned * 30;
        }

        // Assign distinct left-side entry ports on each target node:
        // innermost lane enters lowest, outermost lane enters highest -> zero crossings!
        const backByTarget = new Map();
        for (const item of backEdges) {
          const tid = item.edge.target_id;
          if (!backByTarget.has(tid)) backByTarget.set(tid, []);
          backByTarget.get(tid).push(item);
        }
        for (const [tid, items] of backByTarget.entries()) {
          items.sort((a, b) => b.lane - a.lane); // Outermost lane first -> top port
          const t = layout.pos.get(tid);
          const margin = Math.min(12, t.h * 0.2);
          const usableH = Math.max(8, t.h - margin * 2);
          items.forEach((item, k) => {
            item.targetY =
              items.length === 1
                ? t.y + t.h / 2
                : t.y + margin + (usableH * k) / (items.length - 1);
          });
        }

        const backPlanByIdx = new Map(backEdges.map((item) => [item.idx, item]));
        const placedLabels = [];

        function placeLabel(candidates, text, color, edgeGroup) {
          const w = Math.max(32, text.length * 6.4 + 14);
          const h = 18;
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
          lg.appendChild(
            svgEl("rect", {
              class: "edge-label-bg",
              x: chosen.x - w / 2,
              y: chosen.y - h / 2,
              width: w,
              height: h,
              rx: 9,
              stroke: color,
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

        // 3. Render all edges.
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
            d = roundedOrthogonalPath(pts, 10);

            const midY = (plan.channelY + plan.targetY) / 2;
            labelCandidates = [
              { x: plan.laneX, y: midY },
              { x: plan.laneX, y: midY - 28 },
              { x: plan.laneX, y: midY + 28 },
              { x: plan.laneX, y: midY - 56 },
              { x: plan.laneX, y: midY + 56 },
              { x: (sx + plan.laneX) / 2, y: plan.channelY },
              { x: plan.laneX, y: plan.targetY + 24 },
            ];
          } else {
            const inList = topIn.get(edge.target_id) || [idx];
            const inSlot = inList.indexOf(idx);
            const txp = t.x + (t.w * (inSlot + 1)) / (inList.length + 1);
            const typ = t.y;

            const chain = layout.edgeChains.get(idx) || [edge.source_id, edge.target_id];
            if (chain.length === 2) {
              const dy = Math.max(28, (typ - sy) * 0.48);
              const p0 = { x: sx, y: sy };
              const p1 = { x: sx, y: sy + dy };
              const p2 = { x: txp, y: typ - dy };
              const p3 = { x: txp, y: typ };
              d = `M ${p0.x} ${p0.y} C ${p1.x} ${p1.y}, ${p2.x} ${p2.y}, ${p3.x} ${p3.y}`;
              labelCandidates = [
                cubicPoint(p0, p1, p2, p3, 0.38),
                cubicPoint(p0, p1, p2, p3, 0.5),
                cubicPoint(p0, p1, p2, p3, 0.26),
                cubicPoint(p0, p1, p2, p3, 0.65),
              ];
            } else {
              // Multi-layer forward edge passing cleanly through its reserved dummy corridor.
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
                if (botY > topY) {
                  d += ` L ${dp.cx} ${botY}`;
                }
                curX = dp.cx;
                curY = botY;
              }

              const lastDy = Math.max(18, (typ - curY) * 0.5);
              d += ` C ${curX} ${curY + lastDy}, ${txp} ${typ - lastDy}, ${txp} ${typ}`;

              const [p0, p1, p2, p3] = firstSegPts;
              labelCandidates = [
                cubicPoint(p0, p1, p2, p3, 0.42),
                cubicPoint(p0, p1, p2, p3, 0.58),
                cubicPoint(p0, p1, p2, p3, 0.25),
              ];
            }
          }

          const pathAttrs = {
            d,
            stroke: style.color,
            "marker-end": `url(#arrow-${edge.kind in EDGE_STYLES ? edge.kind : "fallthrough"})`,
          };
          if (style.dash) pathAttrs["stroke-dasharray"] = style.dash;
          g.appendChild(svgEl("path", pathAttrs));
          edgesGroup.appendChild(g);

          const labelText = formatEdgeLabel(edge);
          if (labelText && labelCandidates.length) {
            placeLabel(labelCandidates, labelText, style.color, g);
          }
        });

        // 4. Render real nodes.
        for (const [id, node] of Object.entries(cfg.nodes)) {
          const p = layout.pos.get(id);
          if (!p) continue;

          const color = NODE_COLORS[node.kind] || NODE_COLORS.block;
          const g = svgEl("g", {
            class: "cfg-node" + (id === selectedNodeId ? " selected" : ""),
            "data-id": id,
            transform: `translate(${p.x}, ${p.y})`,
          });

          if (node.kind === "entry" || node.kind === "exit") {
            g.appendChild(
              svgEl("rect", {
                class: "node-shadow",
                x: 2,
                y: 4,
                width: p.w,
                height: p.h,
                rx: p.h / 2,
              })
            );
            g.appendChild(
              svgEl("rect", {
                class: "node-box",
                x: 0,
                y: 0,
                width: p.w,
                height: p.h,
                rx: p.h / 2,
                stroke: color,
              })
            );
            const label = svgEl("text", {
              class: "node-pill-label",
              x: p.w / 2,
              y: p.h / 2 + 4,
              "text-anchor": "middle",
            });
            label.textContent = p.lines[0];
            g.appendChild(label);
          } else {
            const headerH = 24;
            g.appendChild(
              svgEl("rect", {
                class: "node-shadow",
                x: 2,
                y: 4,
                width: p.w,
                height: p.h,
                rx: 8,
              })
            );
            g.appendChild(
              svgEl("rect", {
                class: "node-box",
                x: 0,
                y: 0,
                width: p.w,
                height: p.h,
                rx: 8,
                stroke: color,
              })
            );
            // Header strip
            g.appendChild(
              svgEl("path", {
                class: "node-header",
                d: `M 1 ${headerH} L 1 8 Q 1 1 8 1 L ${p.w - 8} 1 Q ${p.w - 1} 1 ${p.w - 1} 8 L ${p.w - 1} ${headerH} Z`,
              })
            );
            // Left accent bar inside header
            g.appendChild(
              svgEl("rect", {
                x: 8,
                y: 7,
                width: 8,
                height: 8,
                rx: node.kind === "branch" ? 1 : 4,
                transform: node.kind === "branch" ? "rotate(45 12 11)" : "",
                fill: color,
              })
            );
            const kindTxt = svgEl("text", {
              class: "node-kind",
              x: 22,
              y: 15,
              fill: color,
            });
            kindTxt.textContent = node.kind;
            g.appendChild(kindTxt);

            if (node.span) {
              const spanStr =
                node.span.start_line === node.span.end_line
                  ? `L${node.span.start_line}`
                  : `L${node.span.start_line}-${node.span.end_line}`;
              const lineTxt = svgEl("text", {
                class: "node-line",
                x: p.w - 10,
                y: 15,
                "text-anchor": "end",
              });
              lineTxt.textContent = spanStr;
              g.appendChild(lineTxt);
            }

            // Code / summary lines
            p.lines.forEach((line, i) => {
              const t = svgEl("text", {
                class: "node-code",
                x: 12,
                y: headerH + 18 + i * 17,
              });
              t.textContent = line;
              g.appendChild(t);
            });

            if (p.hasJump) {
              const jump = svgEl("text", {
                class: "jump-link",
                x: 12,
                y: p.h - 9,
              });
              jump.textContent = `Open ${node.metadata.defines} →`;
              g.appendChild(jump);
            }
          }

          g.addEventListener("mouseenter", () => highlightNode(id));
          g.addEventListener("mouseleave", () => clearHighlight());
          g.addEventListener("click", (ev) => {
            ev.stopPropagation();
            if (p.hasJump && ev.detail === 2) {
              selectGraph(node.metadata.defines);
              return;
            }
            selectNode(id);
          });

          nodesGroup.appendChild(g);
        }
      }

      function formatEdgeLabel(edge) {
        if (edge.kind === "fallthrough") return "";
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

      function selectNode(nodeId) {
        selectedNodeId = nodeId;
        viewport.querySelectorAll(".cfg-node").forEach((el) => {
          el.classList.toggle("selected", el.getAttribute("data-id") === nodeId);
        });
        renderInspector();
      }

      function renderInspector() {
        const cfg = graphs.get(activeKey);
        const node = cfg && selectedNodeId ? cfg.nodes[selectedNodeId] : null;
        if (!node) {
          inspectorEl.classList.add("hidden");
          return;
        }
        inspectorEl.classList.remove("hidden");

        const incoming = cfg.edges.filter((e) => e.target_id === node.id);
        const outgoing = cfg.edges.filter((e) => e.source_id === node.id);
        const spanText = node.span
          ? `L${node.span.start_line}:${node.span.start_col} – L${node.span.end_line}:${node.span.end_col}`
          : "—";
        const defines = node.metadata && node.metadata.defines;
        const canJump = defines && graphs.has(defines);
        const summary = node.metadata && node.metadata.summary;

        inspectorEl.innerHTML = `
          <div class="inspector-header">
            <h2>${escapeHtml(node.id)}</h2>
            <button class="btn-single" id="close-inspector">✕</button>
          </div>
          <div>
            <div class="meta-row"><span class="k">Kind</span><span>${escapeHtml(node.kind)}</span></div>
            <div class="meta-row"><span class="k">Span</span><span>${escapeHtml(spanText)}</span></div>
            <div class="meta-row"><span class="k">Incoming</span><span>${incoming.length}</span></div>
            <div class="meta-row"><span class="k">Outgoing</span><span>${outgoing.length}</span></div>
          </div>
          ${canJump ? `<button class="jump-btn" id="jump-scope">Open ${escapeHtml(defines)} CFG →</button>` : ""}
          <div>
            <div class="sidebar-title">Source Snippet</div>
            <div class="code-preview">${escapeHtml(node.source_snippet || node.label || "(empty)")}</div>
          </div>
          ${
            summary
              ? `<div><div class="sidebar-title">Summary</div><div class="code-preview">${escapeHtml(summary)}</div></div>`
              : ""
          }
          <div>
            <div class="sidebar-title">Outgoing Edges (${outgoing.length})</div>
            <div class="edge-link-list" id="out-links"></div>
          </div>
          <div>
            <div class="sidebar-title">Incoming Edges (${incoming.length})</div>
            <div class="edge-link-list" id="in-links"></div>
          </div>
        `;

        document.getElementById("close-inspector").addEventListener("click", () => {
          selectedNodeId = null;
          selectNode(null);
        });

        if (canJump) {
          document.getElementById("jump-scope").addEventListener("click", () => {
            selectGraph(defines);
          });
        }

        const outEl = document.getElementById("out-links");
        outgoing.forEach((e) => {
          const btn = document.createElement("button");
          btn.className = "edge-link";
          btn.innerHTML = `<span>${escapeHtml(e.target_id)}</span><span style="color:${(EDGE_STYLES[e.kind] || EDGE_STYLES.fallthrough).color}">${escapeHtml(formatEdgeLabel(e) || e.kind)}</span>`;
          btn.addEventListener("click", () => selectNode(e.target_id));
          outEl.appendChild(btn);
        });

        const inEl = document.getElementById("in-links");
        incoming.forEach((e) => {
          const btn = document.createElement("button");
          btn.className = "edge-link";
          btn.innerHTML = `<span>${escapeHtml(e.source_id)}</span><span style="color:${(EDGE_STYLES[e.kind] || EDGE_STYLES.fallthrough).color}">${escapeHtml(formatEdgeLabel(e) || e.kind)}</span>`;
          btn.addEventListener("click", () => selectNode(e.source_id));
          inEl.appendChild(btn);
        });
      }

      // Pan & zoom helpers (driven via SVG viewBox + opaque background rect to avoid compositor trails).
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
        zoomResetBtn.textContent = `${Math.round(scale * 100)}%`;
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
        const pad = 36;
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
        selectedNodeId = null;
        renderSidebar(searchInput.value);
        renderGraph();
        renderInspector();
        fitToView();
      }

      // Wire events.
      let isDragging = false;
      let didDrag = false;
      let dragStartX = 0;
      let dragStartY = 0;

      canvasWrap.addEventListener("mousedown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        isDragging = true;
        didDrag = false;
        dragStartX = e.clientX - tx;
        dragStartY = e.clientY - ty;
        canvasWrap.classList.add("dragging");
      });

      window.addEventListener("mousemove", (e) => {
        if (!isDragging) return;
        const nextTx = e.clientX - dragStartX;
        const nextTy = e.clientY - dragStartY;
        if (Math.abs(nextTx - tx) > 2 || Math.abs(nextTy - ty) > 2) {
          didDrag = true;
        }
        tx = nextTx;
        ty = nextTy;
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

      canvasWrap.addEventListener("click", () => {
        if (didDrag) {
          didDrag = false;
          return;
        }
        selectedNodeId = null;
        selectNode(null);
      });

      document.getElementById("zoom-in").addEventListener("click", () => zoomBy(1.2));
      document.getElementById("zoom-out").addEventListener("click", () => zoomBy(1 / 1.2));
      document.getElementById("zoom-reset").addEventListener("click", () => zoomBy(1 / scale));
      document.getElementById("zoom-fit").addEventListener("click", fitToView);

      document.getElementById("mode-code").addEventListener("click", () => {
        viewMode = "code";
        document.getElementById("mode-code").classList.add("active");
        document.getElementById("mode-summary").classList.remove("active");
        renderGraph();
      });

      document.getElementById("mode-summary").addEventListener("click", () => {
        viewMode = "summary";
        document.getElementById("mode-summary").classList.add("active");
        document.getElementById("mode-code").classList.remove("active");
        renderGraph();
      });

      const themeBtn = document.getElementById("theme-toggle");
      themeBtn.addEventListener("click", () => {
        const htmlEl = document.documentElement;
        const next = htmlEl.getAttribute("data-theme") === "dark" ? "light" : "dark";
        htmlEl.setAttribute("data-theme", next);
        themeBtn.textContent = next === "dark" ? "Light" : "Dark";
      });

      searchInput.addEventListener("input", () => renderSidebar(searchInput.value));
      window.addEventListener("resize", updateViewBox);
      if (typeof ResizeObserver !== "undefined") {
        new ResizeObserver(() => updateViewBox()).observe(canvasWrap);
      }

      // Initialize.
      initMarkers();
      initLegend();
      renderSidebar();
      renderGraph();
      fitToView();
    })();
  </script>
</body>
</html>
"""
