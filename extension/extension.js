"use strict";

const vscode = require("vscode");
const { spawn, execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const TRIGGER_DIR = path.join(os.homedir(), ".cache", "code-visualisation");
const TRIGGER_FILENAME = "stop-event.json";
const TRIGGER_PATH = path.join(TRIGGER_DIR, TRIGGER_FILENAME);
const ANTIGRAVITY_GEMINI_DIR = path.join(os.homedir(), ".gemini");
const ANTIGRAVITY_PLUGIN_DIR = path.join(
  ANTIGRAVITY_GEMINI_DIR,
  "config",
  "plugins",
  "code-visualisation"
);

/** @type {vscode.OutputChannel | null} */
let outputChannel = null;

function log(message) {
  if (outputChannel) {
    outputChannel.appendLine(`[${new Date().toISOString()}] ${message}`);
  }
}

/**
 * @typedef {{ beforeBlob: string, afterBlob: string, status?: string }} TurnDiffSpec
 * @typedef {{
 *   panel: vscode.WebviewPanel,
 *   uri: vscode.Uri,
 *   mode: "cfg" | "diff" | "turnDiff",
 *   turnDiff?: TurnDiffSpec | null,
 *   renderSeq: number,
 *   disposed: boolean
 * }} PanelEntry
 */

/** @type {Map<string, PanelEntry>} */
const activePanels = new Map();

/** @type {number} */
let lastHandledEventTs = 0;

/** @type {{ timestamp: number, workspace?: string, files: string[], diffs: Record<string, TurnDiffSpec> } | null} */
let lastTurnEvent = null;

/**
 * Resolve the directory containing cli.py and the Python CFG modules.
 * Checks (in order):
 *   1. The repo root relative to the real extension path (live dev / symlinked install)
 *   2. A bundled `python/` folder inside an unpacked standalone .vsix
 */
function resolvePythonDir(context) {
  const realExtPath = fs.realpathSync(context.extensionPath);
  const repoRoot = path.resolve(realExtPath, "..");
  if (fs.existsSync(path.join(repoRoot, "cli.py"))) {
    return repoRoot;
  }
  const bundled = path.join(realExtPath, "python");
  if (fs.existsSync(path.join(bundled, "cli.py"))) {
    return bundled;
  }
  throw new Error(
    `Could not locate cli.py in ${repoRoot} or ${bundled}.`
  );
}

/**
 * Run cli.py and resolve to the generated HTML string.
 */
function generateHtml(context, filePath, sourceText, mode, options = {}) {
  return new Promise((resolve, reject) => {
    const config = vscode.workspace.getConfiguration("codeVisualisation");
    const pythonPath = config.get("pythonPath") || "python3";
    const pyDir = resolvePythonDir(context);
    const cliScript = path.join(pyDir, "cli.py");

    const cliMode = mode === "cfg" ? "cfg" : "diff";
    const args = [cliScript, "--file", filePath, "--mode", cliMode];
    const useStdin = !options.newFile;

    if (options.oldFile) {
      args.push("--old-file", options.oldFile);
    } else if (cliMode === "diff" && options.gitRef) {
      args.push("--ref", options.gitRef);
    }

    if (options.newFile) {
      args.push("--new-file", options.newFile);
    } else {
      args.push("--stdin");
    }

    if (options.title) {
      args.push("--title", options.title);
    }

    const cwd = fs.existsSync(path.dirname(filePath))
      ? path.dirname(filePath)
      : os.homedir();

    const child = spawn(pythonPath, args, {
      cwd,
      env: { ...process.env, PYTHONIOENCODING: "utf-8" },
    });

    let stdout = "";
    let stderr = "";
    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");

    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    child.on("error", (err) => {
      reject(new Error(`Failed to launch '${pythonPath}': ${err.message}`));
    });
    child.on("close", (code) => {
      if (code === 0) {
        resolve(stdout);
      } else {
        reject(new Error(stderr.trim() || `cli.py exited with code ${code}`));
      }
    });

    if (useStdin) {
      child.stdin.write(sourceText || "", "utf8");
    }
    child.stdin.end();
  });
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderErrorHtml(title, message) {
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <style>
    body {
      margin: 0;
      padding: 28px;
      background: #13151a;
      color: #e3e8f2;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .card {
      max-width: 680px;
      background: #1c2029;
      border: 1px solid #4a2430;
      border-radius: 8px;
      padding: 18px 20px;
    }
    h2 { margin: 0 0 10px; font-size: 14px; color: #f499a2; }
    pre {
      margin: 0;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      white-space: pre-wrap;
      color: #c5cde0;
    }
  </style>
</head>
<body>
  <div class="card">
    <h2>${escapeHtml(title)}</h2>
    <pre>${escapeHtml(message)}</pre>
  </div>
</body>
</html>`;
}

function getTurnDiffForFile(filePath) {
  if (!lastTurnEvent || !lastTurnEvent.diffs || typeof lastTurnEvent.diffs !== "object") {
    return null;
  }
  const target = path.resolve(filePath);
  for (const [k, spec] of Object.entries(lastTurnEvent.diffs)) {
    if (path.resolve(k) !== target) continue;
    if (
      spec &&
      typeof spec.beforeBlob === "string" &&
      typeof spec.afterBlob === "string" &&
      fs.existsSync(spec.beforeBlob) &&
      fs.existsSync(spec.afterBlob)
    ) {
      return spec;
    }
  }
  return null;
}

function resolveTargetUri(resourceArg) {
  if (resourceArg instanceof vscode.Uri) {
    return resourceArg;
  }
  // Source Control (scm/resourceState/context) passes a SourceControlResourceState.
  if (resourceArg && resourceArg.resourceUri instanceof vscode.Uri) {
    return resourceArg.resourceUri;
  }
  const editor = vscode.window.activeTextEditor;
  if (editor) {
    return editor.document.uri;
  }
  return null;
}

async function resolveTargetDocument(resourceArg) {
  const uri = resolveTargetUri(resourceArg);
  if (!uri) return null;
  return vscode.workspace.openTextDocument(uri);
}

async function revealLineRange(uri, startLine, endLine) {
  try {
    if (!fs.existsSync(uri.fsPath)) {
      vscode.window.showInformationMessage("This file no longer exists on disk.");
      return;
    }
    const doc = await vscode.workspace.openTextDocument(uri);
    const existingEditor = vscode.window.visibleTextEditors.find(
      (ed) => ed.document.uri.toString() === uri.toString()
    );
    const viewColumn = existingEditor ? existingEditor.viewColumn : vscode.ViewColumn.One;
    const editor = await vscode.window.showTextDocument(doc, {
      viewColumn,
      preserveFocus: false,
    });
    const start = Math.max(0, (startLine || 1) - 1);
    const end = Math.max(start, (endLine || startLine || 1) - 1);
    const endCol = doc.lineAt(Math.min(end, doc.lineCount - 1)).text.length;
    const range = new vscode.Range(start, 0, end, endCol);
    editor.selection = new vscode.Selection(range.start, range.end);
    editor.revealRange(range, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
  } catch (err) {
    vscode.window.showErrorMessage(`Could not jump to line: ${err.message}`);
  }
}

async function updatePanel(context, entry, options = {}) {
  const { panel, uri, mode } = entry;
  const config = vscode.workspace.getConfiguration("codeVisualisation");
  const gitRef = config.get("gitDiffRef") || "HEAD";
  const filePath = uri.fsPath;
  const fileName = path.basename(filePath);
  const preferDisk = Boolean(options.preferDisk);

  entry.renderSeq = (entry.renderSeq || 0) + 1;
  const seq = entry.renderSeq;

  if (mode === "turnDiff") {
    const turnDiff = entry.turnDiff || getTurnDiffForFile(filePath);
    if (!turnDiff || !fs.existsSync(turnDiff.beforeBlob) || !fs.existsSync(turnDiff.afterBlob)) {
      if (!entry.disposed && seq === entry.renderSeq) {
        panel.webview.html = renderErrorHtml(
          "No last-turn diff available",
          `No recent turn diff snapshot found for ${fileName}.`
        );
      }
      return;
    }

    try {
      log(`updatePanel(mode=turnDiff, file=${fileName}, status=${turnDiff.status || "modified"})`);
      const html = await generateHtml(context, filePath, "", "turnDiff", {
        oldFile: turnDiff.beforeBlob,
        newFile: turnDiff.afterBlob,
        title: `Control Flow Diff (Last Turn) — ${fileName}`,
      });
      if (!entry.disposed && seq === entry.renderSeq) {
        panel.webview.html = `${html}\n<!-- refresh:${Date.now()} -->`;
      }
    } catch (err) {
      log(`updatePanel(mode=turnDiff) failed: ${err.message}`);
      if (!entry.disposed && seq === entry.renderSeq) {
        panel.webview.html = renderErrorHtml("Unable to build Last Turn Control Flow Diff", err.message);
      }
    }
    return;
  }

  let sourceText;
  try {
    const openDoc = vscode.workspace.textDocuments.find(
      (d) => d.uri.toString() === uri.toString()
    );
    const useBuffer = !preferDisk && openDoc && openDoc.isDirty;
    sourceText = useBuffer
      ? openDoc.getText()
      : fs.readFileSync(filePath, "utf8");
    log(`updatePanel(mode=${mode}, file=${fileName}, source=${useBuffer ? "buffer" : "disk"})`);
  } catch (err) {
    if (!entry.disposed && seq === entry.renderSeq) {
      panel.webview.html = renderErrorHtml("Unable to read file", err.message);
    }
    return;
  }

  try {
    const html = await generateHtml(context, filePath, sourceText, mode, { gitRef });
    if (!entry.disposed && seq === entry.renderSeq) {
      // Append a unique comment so VS Code never skips re-rendering the webview.
      panel.webview.html = `${html}\n<!-- refresh:${Date.now()} -->`;
    }
  } catch (err) {
    log(`updatePanel(mode=${mode}) failed: ${err.message}`);
    const label =
      mode === "diff"
        ? `Unable to build Control Flow Diff (vs ${gitRef})`
        : "Unable to build Control Flow Graph";
    if (!entry.disposed && seq === entry.renderSeq) {
      panel.webview.html = renderErrorHtml(label, err.message);
    }
  }
}

async function openVisualisation(context, mode, resourceUri, options = {}) {
  const preserveFocus = Boolean(options.preserveFocus);
  log(`openVisualisation(mode=${mode}, uri=${resourceUri ? String(resourceUri) : "active"}, preserveFocus=${preserveFocus})`);

  let targetUri = resolveTargetUri(resourceUri);
  let turnDiff = options.turnDiff || null;

  if (!targetUri) {
    log("openVisualisation: no target URI");
    vscode.window.showWarningMessage("Open a Python file to visualise its control flow.");
    return;
  }
  if (targetUri.scheme !== "file") {
    log(`openVisualisation: unsupported scheme ${targetUri.scheme}`);
    vscode.window.showWarningMessage("Save the Python file to disk before visualising.");
    return;
  }

  // For turnDiff mode, allow files deleted in the turn without requiring openTextDocument.
  if (mode === "turnDiff") {
    if (!turnDiff) {
      turnDiff = getTurnDiffForFile(targetUri.fsPath);
    }
    if (!targetUri.fsPath.endsWith(".py")) {
      vscode.window.showWarningMessage("Code Visualisation currently supports Python (.py) files.");
      return;
    }
  } else {
    const doc = await resolveTargetDocument(resourceUri);
    if (!doc) {
      log("openVisualisation: no target document");
      vscode.window.showWarningMessage("Open a Python file to visualise its control flow.");
      return;
    }
    if (doc.languageId !== "python" && !doc.fileName.endsWith(".py")) {
      log(`openVisualisation: non-python doc ${doc.fileName} (${doc.languageId})`);
      vscode.window.showWarningMessage("Code Visualisation currently supports Python (.py) files.");
      return;
    }
    targetUri = doc.uri;
  }

  const key = `${mode}::${targetUri.toString()}`;
  const existing = activePanels.get(key);
  if (existing) {
    log(`openVisualisation: revealing existing panel for ${key}`);
    if (mode === "turnDiff" && turnDiff) {
      existing.turnDiff = turnDiff;
    }
    existing.panel.reveal(vscode.ViewColumn.Beside, preserveFocus);
    await updatePanel(context, existing, { preferDisk: Boolean(options.preferDisk) });
    return;
  }

  const fileName = path.basename(targetUri.fsPath);
  const title =
    mode === "turnDiff"
      ? `CFG Diff: ${fileName}`
      : mode === "diff"
        ? `CFG Diff (HEAD): ${fileName}`
        : `CFG: ${fileName}`;

  log(`openVisualisation: creating new webview panel '${title}'`);
  const panel = vscode.window.createWebviewPanel(
    "codeVisualisation.cfg",
    title,
    { viewColumn: vscode.ViewColumn.Beside, preserveFocus },
    {
      enableScripts: true,
      retainContextWhenHidden: true,
    }
  );

  /** @type {PanelEntry} */
  const entry = {
    panel,
    uri: targetUri,
    mode,
    turnDiff,
    renderSeq: 0,
    disposed: false,
  };
  activePanels.set(key, entry);

  panel.onDidDispose(() => {
    entry.disposed = true;
    activePanels.delete(key);
  });

  panel.webview.onDidReceiveMessage((msg) => {
    if (msg && msg.type === "revealLine") {
      revealLineRange(targetUri, msg.startLine, msg.endLine);
    }
  });

  await updatePanel(context, entry, { preferDisk: Boolean(options.preferDisk) });
}

function workspaceMatchesEvent(eventWorkspace) {
  if (!eventWorkspace) return true;
  const folders = vscode.workspace.workspaceFolders || [];
  if (folders.length === 0) return false;
  const normEvent = path.resolve(eventWorkspace);
  return folders.some((folder) => {
    const folderPath = path.resolve(folder.uri.fsPath);
    return (
      folderPath === normEvent ||
      folderPath.startsWith(normEvent + path.sep) ||
      normEvent.startsWith(folderPath + path.sep)
    );
  });
}

async function showDiffForFiles(context, files, mode = "turnDiff") {
  const candidates =
    mode === "turnDiff"
      ? files.filter((f) => Boolean(getTurnDiffForFile(f)))
      : files.filter((f) => fs.existsSync(f));

  if (candidates.length === 0) {
    vscode.window.showInformationMessage("No changed Python files found.");
    return;
  }
  if (candidates.length === 1) {
    await openVisualisation(context, mode, vscode.Uri.file(candidates[0]));
    return;
  }

  const folders = vscode.workspace.workspaceFolders || [];
  const rootPath = folders.length > 0 ? folders[0].uri.fsPath : "";
  const picked = await vscode.window.showQuickPick(
    candidates.map((filePath) => ({
      label: path.basename(filePath),
      description: rootPath ? path.relative(rootPath, filePath) : path.dirname(filePath),
      filePath,
    })),
    {
      placeHolder:
        mode === "turnDiff"
          ? "Select a Python file from the most recent turn to show its Control Flow Diff"
          : "Select a changed Python file to show its Control Flow Diff",
    }
  );
  if (picked) {
    await openVisualisation(context, mode, vscode.Uri.file(picked.filePath));
  }
}

function updateStatusBarForLastTurn(statusBarItem) {
  const files =
    lastTurnEvent && Array.isArray(lastTurnEvent.files)
      ? lastTurnEvent.files.filter((f) => Boolean(getTurnDiffForFile(f)))
      : [];

  if (files.length > 0) {
    statusBarItem.text = `$(diff) Last Turn Diff (${files.length} .py)`;
    statusBarItem.tooltip = `Show Control Flow Diff for the most recent turn with changes:\n${files.map((f) => path.basename(f)).join(", ")}`;
    statusBarItem.show();
    return true;
  }
  return false;
}

function getOnAssistantStopBehavior() {
  const config = vscode.workspace.getConfiguration("codeVisualisation");
  const inspected = config.inspect("onAssistantStop");
  if (inspected) {
    const explicit =
      inspected.workspaceFolderValue !== undefined
        ? inspected.workspaceFolderValue
        : inspected.workspaceValue !== undefined
          ? inspected.workspaceValue
          : inspected.globalValue;
    if (explicit !== undefined) return explicit;
  }
  return "autoOpen";
}

function loadValidEventFromDisk() {
  if (!fs.existsSync(TRIGGER_PATH)) return null;
  const event = JSON.parse(fs.readFileSync(TRIGGER_PATH, "utf8"));
  if (!event || typeof event.timestamp !== "number") return null;
  if (!workspaceMatchesEvent(event.workspace)) return null;
  return event;
}

async function handleStopHookEvent(context, statusBarItem) {
  let event;
  try {
    if (!fs.existsSync(TRIGGER_PATH)) return;
    event = JSON.parse(fs.readFileSync(TRIGGER_PATH, "utf8"));
  } catch (err) {
    log(`handleStopHookEvent: parse error: ${err.message}`);
    return;
  }
  if (!event || typeof event.timestamp !== "number") return;
  if (event.timestamp <= lastHandledEventTs) return;
  if (!workspaceMatchesEvent(event.workspace)) {
    const folders = (vscode.workspace.workspaceFolders || []).map((f) => f.uri.fsPath);
    log(`handleStopHookEvent: workspace mismatch event=${event.workspace} open=${JSON.stringify(folders)}`);
    return;
  }

  lastHandledEventTs = event.timestamp;
  const changedFiles = Array.isArray(event.files) ? event.files : [];
  const diffs = event.diffs && typeof event.diffs === "object" ? event.diffs : {};
  log(`handleStopHookEvent: ts=${event.timestamp} files=${JSON.stringify(changedFiles)}`);

  if (changedFiles.length === 0) return;

  lastTurnEvent = {
    timestamp: event.timestamp,
    workspace: event.workspace,
    files: changedFiles,
    diffs,
  };

  updateStatusBarForLastTurn(statusBarItem);

  const behavior = getOnAssistantStopBehavior();
  log(`handleStopHookEvent: behavior=${behavior}`);

  const autoOpenTarget =
    behavior === "autoOpen" && changedFiles.length > 0
      ? path.resolve(changedFiles[0])
      : null;

  // Refresh any already-open panels for files changed in this turn.
  // Skip the auto-open target's turnDiff panel here so openVisualisation doesn't render it twice.
  const touchedSet = new Set(changedFiles.map((f) => path.resolve(f)));
  for (const entry of activePanels.values()) {
    const entryPath = path.resolve(entry.uri.fsPath);
    if (!touchedSet.has(entryPath)) continue;
    if (entry.mode === "turnDiff") {
      entry.turnDiff = getTurnDiffForFile(entryPath);
      if (autoOpenTarget && entryPath === autoOpenTarget) continue;
    }
    updatePanel(context, entry, { preferDisk: true });
  }

  if (behavior === "off") return;

  if (behavior === "autoOpen") {
    const firstFile = changedFiles[0];
    const hasTurnDiff = Boolean(getTurnDiffForFile(firstFile));
    try {
      await openVisualisation(
        context,
        hasTurnDiff ? "turnDiff" : "diff",
        vscode.Uri.file(firstFile),
        { preserveFocus: false, preferDisk: true }
      );
    } catch (err) {
      log(`handleStopHookEvent: openVisualisation failed: ${err.stack || err.message}`);
    }
    return;
  }

  // "notify" — show a concise button to open the Last Turn Control Flow Diff.
  const label =
    changedFiles.length === 1
      ? `Python file changed in last turn: ${path.basename(changedFiles[0])}`
      : `${changedFiles.length} Python files changed in last turn (${changedFiles.slice(0, 2).map((f) => path.basename(f)).join(", ")}${changedFiles.length > 2 ? ", …" : ""})`;

  const choice = await vscode.window.showInformationMessage(
    label,
    "Show Last Turn Diff"
  );
  if (choice === "Show Last Turn Diff") {
    const hasTurnDiff = changedFiles.some((f) => Boolean(getTurnDiffForFile(f)));
    await showDiffForFiles(context, changedFiles, hasTurnDiff ? "turnDiff" : "diff");
  }
}

function quoteShellArg(arg) {
  return `"${String(arg).replace(/(["\\$`])/g, "\\$1")}"`;
}

function writeFileIfChanged(filePath, content) {
  try {
    if (fs.existsSync(filePath) && fs.readFileSync(filePath, "utf8") === content) {
      return;
    }
  } catch (_) {}
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, content, "utf8");
}

/**
 * Automatically register (or disable) the Antigravity PreInvocation + Stop
 * lifecycle hook plugin at `~/.gemini/config/plugins/code-visualisation/` so
 * installing the extension requires no manual hook setup.
 */
function syncAntigravityStopHook(context) {
  try {
    // Only register if Antigravity's ~/.gemini directory exists on this machine.
    if (!fs.existsSync(ANTIGRAVITY_GEMINI_DIR)) return;

    const config = vscode.workspace.getConfiguration("codeVisualisation");
    const behavior = getOnAssistantStopBehavior();
    const pythonPath = config.get("pythonPath") || "python3";

    const pyDir = resolvePythonDir(context);
    const stopHookPath = path.join(pyDir, "stop_hook.py");
    if (!fs.existsSync(stopHookPath)) return;

    const pluginJsonPath = path.join(ANTIGRAVITY_PLUGIN_DIR, "plugin.json");
    const hooksJsonPath = path.join(ANTIGRAVITY_PLUGIN_DIR, "hooks.json");

    const preCmd = `${quoteShellArg(pythonPath)} ${quoteShellArg(stopHookPath)} --event pre-invocation`;
    const stopCmd = `${quoteShellArg(pythonPath)} ${quoteShellArg(stopHookPath)} --event stop`;

    if (behavior === "off") {
      if (fs.existsSync(hooksJsonPath)) {
        const disabledHooks = {
          "code-visualisation-stop": {
            enabled: false,
            PreInvocation: [{ type: "command", command: preCmd, timeout: 10 }],
            Stop: [{ type: "command", command: stopCmd, timeout: 10 }],
          },
        };
        writeFileIfChanged(hooksJsonPath, JSON.stringify(disabledHooks, null, 2) + "\n");
      }
      return;
    }

    const pluginManifest = {
      name: "code-visualisation",
      displayName: "Code Visualisation",
      description:
        "Triggers the Antigravity IDE Control Flow Diff extension with per-turn diffs when the assistant finishes editing Python files.",
      version: context.extension.packageJSON.version || "0.1.5",
    };

    const hooksConfig = {
      "code-visualisation-stop": {
        PreInvocation: [{ type: "command", command: preCmd, timeout: 10 }],
        Stop: [{ type: "command", command: stopCmd, timeout: 10 }],
      },
    };

    writeFileIfChanged(pluginJsonPath, JSON.stringify(pluginManifest, null, 2) + "\n");
    writeFileIfChanged(hooksJsonPath, JSON.stringify(hooksConfig, null, 2) + "\n");
  } catch (err) {
    console.error("[code-visualisation] Failed to sync Antigravity Stop hook:", err);
  }
}

function startStopHookWatcher(context, statusBarItem) {
  try {
    fs.mkdirSync(TRIGGER_DIR, { recursive: true });
    // Load the most recent turn event (so manual status-bar/button clicks work
    // right away) while marking its timestamp handled so we don't auto-pop on startup.
    try {
      const existing = loadValidEventFromDisk();
      if (existing) {
        lastHandledEventTs = existing.timestamp;
        if (Array.isArray(existing.files) && existing.files.length > 0 && existing.diffs) {
          lastTurnEvent = {
            timestamp: existing.timestamp,
            workspace: existing.workspace,
            files: existing.files,
            diffs: existing.diffs,
          };
          updateStatusBarForLastTurn(statusBarItem);
        }
      } else if (fs.existsSync(TRIGGER_PATH)) {
        const raw = JSON.parse(fs.readFileSync(TRIGGER_PATH, "utf8"));
        if (raw && typeof raw.timestamp === "number") {
          lastHandledEventTs = raw.timestamp;
        }
      }
    } catch (_) {}

    let debounceTimer = null;
    const scheduleCheck = () => {
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        debounceTimer = null;
        handleStopHookEvent(context, statusBarItem);
      }, 60);
    };

    // Do not filter on `filename`: macOS FSEvents often coalesces os.replace()
    // onto the temporary filename instead of `stop-event.json`.
    const watcher = fs.watch(TRIGGER_DIR, () => {
      scheduleCheck();
    });

    // Lightweight mtime poll fallback in case FSEvents drops an event.
    let lastMtimeMs = 0;
    try {
      if (fs.existsSync(TRIGGER_PATH)) {
        lastMtimeMs = fs.statSync(TRIGGER_PATH).mtimeMs;
      }
    } catch (_) {}

    const pollTimer = setInterval(() => {
      try {
        if (!fs.existsSync(TRIGGER_PATH)) return;
        const mtimeMs = fs.statSync(TRIGGER_PATH).mtimeMs;
        if (mtimeMs > lastMtimeMs) {
          lastMtimeMs = mtimeMs;
          handleStopHookEvent(context, statusBarItem);
        }
      } catch (_) {}
    }, 750);

    context.subscriptions.push({
      dispose() {
        if (debounceTimer) clearTimeout(debounceTimer);
        clearInterval(pollTimer);
        watcher.close();
      },
    });
  } catch (err) {
    console.error("[code-visualisation] Failed to watch stop-hook trigger:", err);
  }
}

function getLiveChangedPythonFiles() {
  const folders = vscode.workspace.workspaceFolders || [];
  const results = [];
  const seen = new Set();
  for (const folder of folders) {
    const cwd = folder.uri.fsPath;
    try {
      const repoRoot = execFileSync("git", ["rev-parse", "--show-toplevel"], {
        cwd,
        encoding: "utf8",
        stdio: ["ignore", "pipe", "ignore"],
      }).trim();
      const statusOut = execFileSync("git", ["status", "--porcelain=v1", "-uall"], {
        cwd: repoRoot,
        encoding: "utf8",
        stdio: ["ignore", "pipe", "ignore"],
      });
      for (const rawLine of statusOut.split("\n")) {
        if (rawLine.length < 4) continue;
        const status = rawLine.slice(0, 2);
        if (status.includes("D")) continue;
        let rel = rawLine.slice(3).trim();
        if (rel.includes(" -> ")) rel = rel.split(" -> ")[1].trim();
        rel = rel.replace(/^"|"$/g, "");
        if (!rel.endsWith(".py")) continue;
        const full = path.resolve(repoRoot, rel);
        if (!seen.has(full) && fs.existsSync(full)) {
          seen.add(full);
          results.push(full);
        }
      }
    } catch (_) {}
  }
  return results;
}

function activate(context) {
  outputChannel = vscode.window.createOutputChannel("Code Visualisation");
  context.subscriptions.push(outputChannel);
  log(`activate: extPath=${context.extensionPath} version=${context.extension.packageJSON.version}`);

  const statusBarItem = vscode.window.createStatusBarItem(
    vscode.StatusBarAlignment.Right,
    100
  );
  statusBarItem.command = "codeVisualisation.showChangedDiff";
  statusBarItem.text = "$(diff) Control Flow Diff";
  context.subscriptions.push(statusBarItem);

  const updateStatusBarForEditor = (editor) => {
    if (updateStatusBarForLastTurn(statusBarItem)) {
      return;
    }
    if (editor && (editor.document.languageId === "python" || editor.document.fileName.endsWith(".py"))) {
      statusBarItem.text = "$(diff) Control Flow Diff";
      statusBarItem.tooltip = `Show Control Flow Diff for ${path.basename(editor.document.fileName)}`;
      statusBarItem.show();
    } else {
      statusBarItem.hide();
    }
  };
  updateStatusBarForEditor(vscode.window.activeTextEditor);

  context.subscriptions.push(
    vscode.commands.registerCommand("codeVisualisation.showControlFlow", (uri) =>
      openVisualisation(context, "cfg", uri)
    ),
    vscode.commands.registerCommand("codeVisualisation.showLastTurnDiff", async (uri) => {
      const targetUri = resolveTargetUri(uri);
      if (targetUri && targetUri.scheme === "file" && getTurnDiffForFile(targetUri.fsPath)) {
        await openVisualisation(context, "turnDiff", targetUri);
        return;
      }
      // Fall back to Git HEAD diff if the file has no recorded last-turn diff.
      await openVisualisation(context, "diff", uri);
    }),
    vscode.commands.registerCommand("codeVisualisation.showGitDiff", (uri) =>
      openVisualisation(context, "diff", uri)
    ),
    vscode.commands.registerCommand("codeVisualisation.showChangedDiff", async () => {
      const turnFiles =
        lastTurnEvent && Array.isArray(lastTurnEvent.files)
          ? lastTurnEvent.files.filter((f) => Boolean(getTurnDiffForFile(f)))
          : [];
      if (turnFiles.length > 0) {
        await showDiffForFiles(context, turnFiles, "turnDiff");
        return;
      }

      const liveChanged = getLiveChangedPythonFiles();
      const editor = vscode.window.activeTextEditor;
      if (liveChanged.length > 0) {
        await showDiffForFiles(context, liveChanged, "diff");
      } else if (editor && (editor.document.languageId === "python" || editor.document.fileName.endsWith(".py"))) {
        await openVisualisation(context, "diff", editor.document.uri);
      } else {
        vscode.window.showInformationMessage("No recent Python turn diffs or git changes found in this workspace.");
      }
    }),
    vscode.window.registerUriHandler({
      handleUri(uri) {
        const params = new URLSearchParams(uri.query);
        const fileParam = params.get("file");
        const mode = uri.path === "/cfg" ? "cfg" : uri.path === "/git-diff" ? "diff" : "turnDiff";
        if (fileParam) {
          const target = vscode.Uri.file(fileParam);
          const resolvedMode =
            mode === "turnDiff" && !getTurnDiffForFile(fileParam) ? "diff" : mode;
          openVisualisation(context, resolvedMode, target);
        }
      },
    }),
    vscode.window.onDidChangeActiveTextEditor(updateStatusBarForEditor),
    vscode.workspace.onDidChangeConfiguration((ev) => {
      if (
        ev.affectsConfiguration("codeVisualisation.onAssistantStop") ||
        ev.affectsConfiguration("codeVisualisation.pythonPath")
      ) {
        syncAntigravityStopHook(context);
      }
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      const config = vscode.workspace.getConfiguration("codeVisualisation");
      if (!config.get("autoRefreshOnSave", true)) {
        return;
      }
      const docKey = doc.uri.toString();
      for (const entry of activePanels.values()) {
        if (entry.mode !== "turnDiff" && entry.uri.toString() === docKey) {
          updatePanel(context, entry);
        }
      }
    })
  );

  // Refresh open CFG / Git-HEAD diff panels when a .py file changes on disk externally.
  // (turnDiff panels stay pinned to the most recent turn with a change until Stop updates them.)
  const pyWatcher = vscode.workspace.createFileSystemWatcher("**/*.py");
  const refreshOpenPanelsForUri = (uri) => {
    const targetPath = path.resolve(uri.fsPath);
    for (const entry of activePanels.values()) {
      if (entry.mode !== "turnDiff" && path.resolve(entry.uri.fsPath) === targetPath) {
        updatePanel(context, entry, { preferDisk: true });
      }
    }
  };
  pyWatcher.onDidChange(refreshOpenPanelsForUri);
  pyWatcher.onDidCreate(refreshOpenPanelsForUri);
  context.subscriptions.push(pyWatcher);

  syncAntigravityStopHook(context);
  startStopHookWatcher(context, statusBarItem);
}

function deactivate() {
  activePanels.clear();
}

module.exports = { activate, deactivate };
