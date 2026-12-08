"""Run EnigmaBrowser's diagnostics and print the results.

    python diagnostics.py [--proxy PROXY_URL] [--external]

Without --external only local checks run and no third-party endpoint is contacted.
"""

import argparse
import sys

from enigmabrowser.diagnostics import run_diagnostics

parser = argparse.ArgumentParser()
parser.add_argument("--proxy")
parser.add_argument("--external", action="store_true")
args = parser.parse_args()

report = run_diagnostics(proxy=args.proxy, external=args.external,
                         on_result=lambda r: print(f"[{r.status:>5}] {r.id}: {r.summary}", flush=True))
sys.exit(0 if report.ok else 10)
