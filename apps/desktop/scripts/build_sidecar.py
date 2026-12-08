"""Build the `enigmabrowser` CLI as a self-contained folder for the Desktop Manager.

The Tauri bundle ships it as a resource (`src-tauri/binaries/enigmabrowser-cli/` ->
`<resources>/cli/`), so the Manager needs no system Python. A one-folder build is
used instead of one-file so each CLI invocation starts without unpacking ~100 MB
(the Playwright driver) to a temporary directory.

Usage (from apps/desktop, with the Python package installed in the active env):
    python scripts/build_sidecar.py            # build
    python scripts/build_sidecar.py --check    # build, then run `version --json` and an rpc round-trip
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parent
OUT = DESKTOP / "src-tauri" / "binaries"
NAME = "enigmabrowser-cli"

ENTRY = """import sys
from enigmabrowser.cli import main

if __name__ == "__main__":
    sys.exit(main())
"""


def build() -> Path:
    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        sys.exit("PyInstaller is required: pip install pyinstaller")
    with tempfile.TemporaryDirectory() as tmp:
        entry = Path(tmp) / "enigmabrowser_cli.py"
        entry.write_text(ENTRY, encoding="utf-8")
        args = [
            str(entry), "--name", NAME, "--onedir", "--noconfirm", "--clean", "--console",
            "--distpath", str(OUT), "--workpath", str(Path(tmp) / "build"), "--specpath", tmp,
            "--collect-data", "enigmabrowser",      # gateways.json, schema.sql, probe.html
            "--collect-all", "playwright",          # Playwright driver (node + package)
            "--collect-submodules", "keyring",      # OS credential store backends
            "--copy-metadata", "playwright",        # `version` reports the Playwright version
            "--copy-metadata", "enigmabrowser",
        ]
        if sys.platform == "win32":
            args += ["--hidden-import", "win32ctypes.core"]
        pyinstaller.run(args)
    target = OUT / NAME
    exe = target / (NAME + (".exe" if sys.platform == "win32" else ""))
    if not exe.exists():
        sys.exit(f"build did not produce {exe}")
    return exe


def check(exe: Path) -> None:
    version = json.loads(subprocess.run([str(exe), "version", "--json"], check=True, capture_output=True, text=True).stdout)
    print(f"version --json: sdk {version['sdk']}, playwright {version['playwright']}")
    proc = subprocess.run([str(exe), "rpc"], input=json.dumps({"id": 1, "argv": ["enigmaproxy", "products", "--json"]}) + "\n",
                          check=True, capture_output=True, text=True)
    reply = json.loads(proc.stdout.splitlines()[0])
    products = json.loads(reply["stdout"])
    if reply["code"] != 0 or not products:
        sys.exit(f"rpc round-trip failed: {reply}")
    print(f"rpc round-trip: {len(products)} products")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="smoke-test the built CLI")
    args = parser.parse_args()
    if (OUT / NAME).exists():
        shutil.rmtree(OUT / NAME)
    exe = build()
    size = sum(f.stat().st_size for f in (OUT / NAME).rglob("*") if f.is_file())
    print(f"built {exe} ({size / 1e6:.0f} MB folder)")
    if args.check:
        check(exe)


if __name__ == "__main__":
    main()
