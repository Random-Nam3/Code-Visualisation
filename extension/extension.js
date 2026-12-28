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

/** @type {Map<string, { panel: vscode.WebviewPanel, uri: vscode.Uri, mode: "cfg" | "diff" }>} */
const activePanels = new Map();

/** @type {number} */
let lastHandledEventTs = 0;

/** @type {string[]} */
let lastChangedPyFiles = [];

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
 * Run cli.py with the given source text on stdin and resolve to the HTML string.
 */
function generateHtml(context, filePath, sourceText, mode, gitRef) {
  return new Promise((resolve, reject) => {
    const config = vscode.workspace.getConfiguration("codeVisualisation");
    const pythonPath = config.get("pythonPath") || "python3";
    const pyDir = resolvePythonDir(context);
    const cliScript = path.join(pyDir, "cli.py");

    const args = [cliScript, "--file", filePath, "--mode", mode, "--stdin"];
    if (mode === "diff" && gitRef) {
      args.push("--ref", gitRef);
    }

    const child = spawn(pythonPath, args, {
      cwd: path.dirname(filePath),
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

    child.stdin.write(sourceText, "utf8");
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

async function resolveTargetDocument(resourceArg) {
  if (resourceArg instanceof vscode.Uri) {
    return vscode.workspace.openTextDocument(resourceArg);
  }
  // Source Control (scm/resourceState/context) passes a SourceControlResourceState.
  if (resourceArg && resourceArg.resourceUri instanceof vscode.Uri) {
    return vscode.workspace.openTextDocument(resourceArg.resourceUri);
  }
  const editor = vscode.window.activeTextEditor;
  if (editor) {
    return editor.document;
  }
  return null;
}

async function revealLineRange(uri, startLine, endLine) {
  try {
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

async function updatePanel(context, entry) {
  const { panel, uri, mode } = entry;
  const config = vscode.workspace.getConfiguration("codeVisualisation");
  const gitRef = config.get("gitDiffRef") || "HEAD";
  const filePath = uri.fsPath;

  let sourceText;
  try {
    const openDoc = vscode.workspace.textDocuments.find(
      (d) => d.uri.toString() === uri.toString()
    );
    // Only read from the editor buffer if the user has unsaved edits;
    // otherwise read fresh from disk so external/git changes are never stale.
    sourceText =
      openDoc && openDoc.isDirty
        ? openDoc.getText()
        : fs.readFileSync(filePath, "utf8");
  } catch (err) {
    panel.webview.html = renderErrorHtml("Unable to read file", err.message);
    return;
  }

  try {
    const html = await generateHtml(context, filePath, sourceText, mode, gitRef);
    // Append a unique comment so VS Code never skips re-rendering the webview.
    panel.webview.html = `${html}\n<!-- refresh:${Date.now()} -->`;
  } catch (err) {
    const label =
      mode === "diff"
        ? `Unable to build Control Flow Diff (vs ${gitRef})`
        : "Unable to build Control Flow Graph";
    panel.webview.html = renderErrorHtml(label, err.message);
  }
}

async function openVisualisation(context, mode, resourceUri, options = {}) {
  const preserveFocus = Boolean(options.preserveFocus);
  log(`openVisualisation(mode=${mode}, uri=${resourceUri ? String(resourceUri) : "active"}, preserveFocus=${preserveFocus})`);
  const doc = await resolveTargetDocument(resourceUri);
  if (!doc) {
    log("openVisualisation: no target document");
    vscode.window.showWarningMessage("Open a Python file to visualise its control flow.");
    return;
  }
  if (doc.uri.scheme !== "file") {
    log(`openVisualisation: unsupported scheme ${doc.uri.scheme}`);
    vscode.window.showWarningMessage("Save the Python file to disk before visualising.");
    return;
  }
  if (doc.languageId !== "python" && !doc.fileName.endsWith(".py")) {
    log(`openVisualisation: non-python doc ${doc.fileName} (${doc.languageId})`);
    vscode.window.showWarningMessage("Code Visualisation currently supports Python (.py) files.");
    return;
  }

  const key = `${mode}::${doc.uri.toString()}`;
  const existing = activePanels.get(key);
  if (existing) {
    log(`openVisualisation: revealing existing panel for ${key}`);
    existing.panel.reveal(vscode.ViewColumn.Beside, preserveFocus);
    await updatePanel(context, existing);
    return;
  }

  const fileName = path.basename(doc.fileName);
  const title =
    mode === "diff" ? `CFG Diff: ${fileName}` : `CFG: ${fileName}`;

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

  const entry = { panel, uri: doc.uri, mode };
  activePanels.set(key, entry);

  panel.onDidDispose(() => {
    activePanels.delete(key);
  });

  panel.webview.onDidReceiveMessage((msg) => {
    if (msg && msg.type === "revealLine") {
      revealLineRange(doc.uri, msg.startLine, msg.endLine);
    }
  });

  await updatePanel(context, entry);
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

async function showDiffForFiles(context, files) {
  const existingFiles = files.filter((f) => fs.existsSync(f));
  if (existingFiles.length === 0) {
    vscode.window.showInformationMessage("No changed Python files found on disk.");
    return;
  }
  if (existingFiles.length === 1) {
    await openVisualisation(context, "diff", vscode.Uri.file(existingFiles[0]));
    return;
  }

  const folders = vscode.workspace.workspaceFolders || [];
  const rootPath = folders.length > 0 ? folders[0].uri.fsPath : "";
  const picked = await vscode.window.showQuickPick(
    existingFiles.map((filePath) => ({
      label: path.basename(filePath),
      description: rootPath ? path.relative(rootPath, filePath) : path.dirname(filePath),
      filePath,
    })),
    { placeHolder: "Select a changed Python file to show its Control Flow Diff" }
  );
  if (picked) {
    await openVisualisation(context, "diff", vscode.Uri.file(picked.filePath));
  }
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
  const revertedFiles = Array.isArray(event.revertedFiles) ? event.revertedFiles : [];
  const allChanged = Array.isArray(event.allChangedFiles) ? event.allChangedFiles : changedFiles;
  log(`handleStopHookEvent: ts=${event.timestamp} files=${JSON.stringify(changedFiles)} reverted=${JSON.stringify(revertedFiles)}`);

  lastChangedPyFiles = allChanged;

  // Refresh any already-open panels for changed OR reverted files immediately.
  const touchedSet = new Set(
    [...changedFiles, ...revertedFiles].map((f) => path.resolve(f))
  );
  for (const entry of activePanels.values()) {
    if (touchedSet.has(path.resolve(entry.uri.fsPath))) {
      updatePanel(context, entry);
    }
  }

  // Update the status bar shortcut to reflect current dirty Python files.
  if (allChanged.length > 0) {
    statusBarItem.text = `$(diff) Control Flow Diff (${allChanged.length} .py)`;
    statusBarItem.tooltip = `Show Control Flow Diff for changed Python files:\n${allChanged.map((f) => path.basename(f)).join(", ")}`;
    statusBarItem.show();
  } else {
    statusBarItem.text = "$(diff) Control Flow Diff";
    statusBarItem.tooltip = "Show Control Flow Diff";
  }

  if (changedFiles.length === 0) return;

  const behavior = getOnAssistantStopBehavior();
  log(`handleStopHookEvent: behavior=${behavior}`);
  if (behavior === "off") return;

  if (behavior === "autoOpen") {
    try {
      await openVisualisation(context, "diff", vscode.Uri.file(changedFiles[0]), {
        preserveFocus: false,
      });
    } catch (err) {
      log(`handleStopHookEvent: openVisualisation failed: ${err.stack || err.message}`);
    }
    return;
  }

  // Default: "notify" — show a concise button to open the Control Flow Diff.
  const label =
    changedFiles.length === 1
      ? `Python file changed: ${path.basename(changedFiles[0])}`
      : `${changedFiles.length} Python files changed (${changedFiles.slice(0, 2).map((f) => path.basename(f)).join(", ")}${changedFiles.length > 2 ? ", …" : ""})`;

  const choice = await vscode.window.showInformationMessage(
    label,
    "Show Control Flow Diff"
  );
  if (choice === "Show Control Flow Diff") {
    await showDiffForFiles(context, changedFiles);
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
 * Automatically register (or disable) the Antigravity Stop lifecycle hook
 * plugin at `~/.gemini/config/plugins/code-visualisation/` so installing the
 * extension requires no manual hook setup.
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

    if (behavior === "off") {
      if (fs.existsSync(hooksJsonPath)) {
        const disabledHooks = {
          "code-visualisation-stop": {
            enabled: false,
            Stop: [
              {
                type: "command",
                command: `${quoteShellArg(pythonPath)} ${quoteShellArg(stopHookPath)}`,
                timeout: 10,
              },
            ],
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
        "Triggers the Antigravity IDE Control Flow Diff extension when the assistant finishes editing Python files.",
      version: "0.1.0",
    };

    const hooksConfig = {
      "code-visualisation-stop": {
        Stop: [
          {
            type: "command",
            command: `${quoteShellArg(pythonPath)} ${quoteShellArg(stopHookPath)}`,
            timeout: 10,
          },
        ],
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
    // Ignore stale events written before this IDE window started.
    if (fs.existsSync(TRIGGER_PATH)) {
      try {
        const existing = JSON.parse(fs.readFileSync(TRIGGER_PATH, "utf8"));
        if (existing && typeof existing.timestamp === "number") {
          lastHandledEventTs = existing.timestamp;
        }
      } catch (_) {}
    }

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
    if (editor && (editor.document.languageId === "python" || editor.document.fileName.endsWith(".py"))) {
      if (lastChangedPyFiles.length === 0) {
        statusBarItem.text = "$(diff) Control Flow Diff";
        statusBarItem.tooltip = `Show Control Flow Diff for ${path.basename(editor.document.fileName)}`;
      }
      statusBarItem.show();
    } else if (lastChangedPyFiles.length === 0) {
      statusBarItem.hide();
    }
  };
  updateStatusBarForEditor(vscode.window.activeTextEditor);

  context.subscriptions.push(
    vscode.commands.registerCommand("codeVisualisation.showControlFlow", (uri) =>
      openVisualisation(context, "cfg", uri)
    ),
    vscode.commands.registerCommand("codeVisualisation.showGitDiff", (uri) =>
      openVisualisation(context, "diff", uri)
    ),
    vscode.commands.registerCommand("codeVisualisation.showChangedDiff", async () => {
      const liveChanged = getLiveChangedPythonFiles();
      lastChangedPyFiles = liveChanged;
      const editor = vscode.window.activeTextEditor;
      if (liveChanged.length > 0) {
        statusBarItem.text = `$(diff) Control Flow Diff (${liveChanged.length} .py)`;
        statusBarItem.show();
        await showDiffForFiles(context, liveChanged);
      } else if (editor && (editor.document.languageId === "python" || editor.document.fileName.endsWith(".py"))) {
        statusBarItem.text = "$(diff) Control Flow Diff";
        await openVisualisation(context, "diff", editor.document.uri);
      } else {
        statusBarItem.text = "$(diff) Control Flow Diff";
        vscode.window.showInformationMessage("No changed Python files found in this workspace.");
      }
    }),
    vscode.window.registerUriHandler({
      handleUri(uri) {
        const params = new URLSearchParams(uri.query);
        const fileParam = params.get("file");
        const mode = uri.path === "/cfg" ? "cfg" : "diff";
        if (fileParam) {
          openVisualisation(context, mode, vscode.Uri.file(fileParam));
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
        if (entry.uri.toString() === docKey) {
          updatePanel(context, entry);
        }
      }
    })
  );

  // Also refresh any open panel when its .py file changes on disk externally (e.g. git revert or assistant edit).
  const pyWatcher = vscode.workspace.createFileSystemWatcher("**/*.py");
  const refreshOpenPanelsForUri = (uri) => {
    const targetPath = path.resolve(uri.fsPath);
    for (const entry of activePanels.values()) {
      if (path.resolve(entry.uri.fsPath) === targetPath) {
        updatePanel(context, entry);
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
