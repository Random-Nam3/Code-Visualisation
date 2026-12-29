This project is an extension which shows the control flow of python files, and shows the diff control flow graph for changes made by agents
, giving you an interactive way to see the code changes that have been made.

Future additions include
- LLM generated sections for each node instead of code snippets using a quick local LLM
- LLM summaries for changes
- Potential future views

How to Run
----------

Requirements:
- Python 3.9+ (uses only the Python standard library)
- git on PATH (for diff views)

1. Run as an Antigravity IDE / VS Code Extension

  Option A - Build and install the .vsix package:
    python3 extension/build_vsix.py

  Then install the generated extension/code-visualisation-0.1.4.vsix via
  Extensions -> "Install from VSIX...", or from the terminal:
    "/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide" --install-extension extension/code-visualisation-0.1.4.vsix --force
  (For VS Code, use: code --install-extension extension/code-visualisation-0.1.4.vsix)

  Option B - Local dev symlink (changes take effect without rebuilding):
    ln -s "$(pwd)/extension" ~/.antigravity-ide/extensions/local.code-visualisation-0.1.4
  Then run "Developer: Reload Window" in Antigravity IDE.

  Using the extension:
  - Open a .py file and use the Show Control Flow / Show Control Flow Diff
    buttons in the editor title bar, Explorer/Source Control context menus,
    status bar, or Command Palette ("Code Visualisation: Show Control Flow"
    / "Code Visualisation: Show Control Flow Diff (vs Git HEAD)").
  - In Antigravity IDE, the extension automatically registers a Stop hook on
    activation so the diff view opens/refreshes whenever an agent turn modifies
    .py files (configured via codeVisualisation.onAssistantStop: "autoOpen",
    "notify", or "off").

2. Run Standalone via CLI

  Control flow graph:
    python3 cli.py --file path/to/file.py --mode cfg --output cfg.html

  Control flow diff against Git HEAD (or another ref):
    python3 cli.py --file path/to/file.py --mode diff --ref HEAD --output diff.html

  Open the generated HTML file in your browser to view the interactive graph.

