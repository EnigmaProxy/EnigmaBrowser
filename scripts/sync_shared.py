#!/usr/bin/env python3
"""Copy canonical shared specs from ``spec/`` (and LICENSE/NOTICE) into each package.

The Python and JavaScript packages must be installable on their own, so they
ship copies of the shared data files. Run this after editing anything in
``spec/``; ``--check`` (used in CI) fails if any copy has drifted.
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPIES = {
    ROOT / "spec/enigmaproxy/gateways.json": [
        ROOT / "packages/python/src/enigmabrowser/data/gateways.json",
        ROOT / "packages/javascript/src/data/gateways.json",
    ],
    ROOT / "spec/store/schema.sql": [
        ROOT / "packages/python/src/enigmabrowser/data/schema.sql",
    ],
    # Published packages carry the license and attribution notices.
    ROOT / "LICENSE": [ROOT / "packages/python/LICENSE", ROOT / "packages/javascript/LICENSE"],
    ROOT / "NOTICE": [ROOT / "packages/python/NOTICE", ROOT / "packages/javascript/NOTICE"],
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="only verify copies are up to date")
    args = parser.parse_args()
    drift = []
    for source, targets in COPIES.items():
        for target in targets:
            if target.exists() and filecmp.cmp(source, target, shallow=False):
                continue
            if args.check:
                drift.append(target.relative_to(ROOT))
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                print(f"updated {target.relative_to(ROOT)}")
    if drift:
        print("out of date (run scripts/sync_shared.py):", *drift, sep="\n  ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
