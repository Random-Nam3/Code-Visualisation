# Code Visualisation (Control Flow)

Interactive Python control flow graph and Git diff visualizer for Antigravity IDE and VS Code.

## Features

- **Show Control Flow**: Opens an interactive dark-mode flowchart beside your Python file (`Code Visualisation: Show Control Flow`), rendering live unsaved edits as well as saved files.
- **Show Control Flow Diff (vs Git HEAD)**: Compares the current file against a Git revision (`HEAD` by default) in a single merged graph:
  - **Added nodes**: solid dark green background with emerald border.
  - **Removed nodes**: solid dark crimson background, dashed red border, and strikethrough text.
  - **Partially modified nodes**: wide diagonal stripes (green/slate for additions, red/slate for removals, green/red for both) with inline `+` / `-` lines.
  - **Unchanged nodes & edges**: softly dimmed so changes stand out immediately.
- **Interactive Canvas**:
  - Drag to pan, scroll to zoom, and double-click the canvas background to fit to screen.
  - **Expand / collapse large nodes**: multi-line nodes (>16 lines) and large diff hunks automatically collapse; double-click a collapsed node to expand it in place and double-click again to collapse.
  - **Click-to-code navigation**: click any node to jump to and highlight its lines in the editor; click a `def` node (`↗`) to switch to that function's control flow graph.
  - **Hover edge tracing**: hovering a node highlights its incoming and outgoing edges while dimming unrelated paths.
- **Auto-Refresh on Save**: Open control flow and diff panels automatically refresh on save while preserving your selected function scope.
- **Antigravity Assistant `Stop` Hook Integration**: On activation, the extension automatically registers a `Stop` hook plugin (`~/.gemini/config/plugins/code-visualisation/`) pointing to its bundled `stop_hook.py` (no manual setup required, and automatically disabled if `codeVisualisation.onAssistantStop` is set to `"off"`). Finishing an assistant turn that modified `.py` files refreshes open panels, updates the status bar shortcut, and surfaces a **Show Control Flow Diff** prompt (or auto-opens the diff view).

## Where to Open It

- **Editor title bar** (top-right on `.py` files): **Show Control Flow** and **Show Control Flow Diff** icons.
- **Source Control (Git Changes)**: inline **Show Control Flow Diff** button on modified `.py` files.
- **Explorer context menu**: right-click any `.py` file.
- **Status bar**: `Control Flow Diff` shortcut on active/changed Python files.
- **Command Palette** (`Cmd+Shift+P` / `Ctrl+Shift+P`):
  - `Code Visualisation: Show Control Flow`
  - `Code Visualisation: Show Control Flow Diff (vs Git HEAD)`

## Settings

| Setting | Default | Description |
| :--- | :--- | :--- |
| `codeVisualisation.pythonPath` | `"python3"` | Path to the Python 3 interpreter used to build control flow graphs. |
| `codeVisualisation.autoRefreshOnSave` | `true` | Automatically refresh open panels when the Python file is saved. |
| `codeVisualisation.gitDiffRef` | `"HEAD"` | Default Git revision to diff against (e.g. `HEAD`, `main`). |
| `codeVisualisation.onAssistantStop` | `"autoOpen"` | Behavior when the Antigravity assistant finishes a turn with changed `.py` files: `"autoOpen"`, `"notify"`, or `"off"`. |

## Requirements

- Python 3.9+ (uses only the Python standard library).
- `git` on `PATH` (for Git diff views).

## Local Development & Packaging

### Live symlink install (no file copies)

Symlink this `extension/` directory directly into Antigravity IDE's extensions folder so edits to the Python modules and `extension.js` take effect immediately:

```bash
ln -s /path/to/CodeVisualisation/extension ~/.antigravity-ide/extensions/local.code-visualisation-0.1.0
```

Then run **Developer: Reload Window** in Antigravity IDE.

### Building a standalone `.vsix`

To package a distributable `.vsix` (streams the core Python modules straight from the repository root into the archive without copying files into `extension/`):

```bash
python3 extension/build_vsix.py
```

Install the generated `.vsix` via **Extensions → Install from VSIX...** or:

```bash
"/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide" --install-extension extension/code-visualisation-0.1.0.vsix --force
```
