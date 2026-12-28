"""Package the Antigravity IDE / VS Code extension into a standalone .vsix.

Streams the extension files and core Python modules directly from the repository
into a standard OPC VSIX zip archive without copying files into ``extension/``.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
import zipfile

EXTENSION_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXTENSION_DIR.parent

PYTHON_FILES = (
    "models.py",
    "control_flow.py",
    "diff.py",
    "display.py",
    "cli.py",
    "stop_hook.py",
)

EXTENSION_FILES = (
    "package.json",
    "extension.js",
    "README.md",
)

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json"/>
  <Default Extension=".js" ContentType="application/javascript"/>
  <Default Extension=".py" ContentType="text/x-python"/>
  <Default Extension=".md" ContentType="text/markdown"/>
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""


def _build_manifest(pkg: dict) -> str:
    publisher = html.escape(pkg["publisher"])
    name = html.escape(pkg["name"])
    version = html.escape(pkg["version"])
    display_name = html.escape(pkg.get("displayName", name))
    description = html.escape(pkg.get("description", ""))
    vscode_engine = html.escape(pkg["engines"]["vscode"])
    categories = ",".join(pkg.get("categories", []))

    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Categories>{html.escape(categories)}</Categories>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
  </Assets>
  <Properties>
    <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{vscode_engine}"/>
  </Properties>
</PackageManifest>
"""


def build() -> Path:
    pkg = json.loads((EXTENSION_DIR / "package.json").read_text(encoding="utf-8"))
    out_path = EXTENSION_DIR / f"{pkg['name']}-{pkg['version']}.vsix"

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("extension.vsixmanifest", _build_manifest(pkg))
        for rel in EXTENSION_FILES:
            zf.write(EXTENSION_DIR / rel, f"extension/{rel}")
        for fname in PYTHON_FILES:
            zf.write(REPO_ROOT / fname, f"extension/python/{fname}")

    return out_path


if __name__ == "__main__":
    vsix_path = build()
    print(f"Built VSIX: {vsix_path} ({vsix_path.stat().st_size:,} bytes)")
