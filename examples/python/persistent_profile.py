"""Keep cookies and storage between runs in a profile directory.

    python persistent_profile.py ./my-profile [--proxy PROXY_URL]

Run it twice: the second run finds the localStorage value written by the first.
"""

import argparse

from enigmabrowser import launch_persistent_context

parser = argparse.ArgumentParser()
parser.add_argument("profile_dir")
parser.add_argument("--url", default="https://example.com")
parser.add_argument("--proxy")
args = parser.parse_args()

with launch_persistent_context(args.profile_dir, proxy=args.proxy, locale="en-US") as ctx:
    page = ctx.page()
    page.goto(args.url)
    previous = page.evaluate("localStorage.getItem('eb-example-visits')")
    visits = int(previous or 0) + 1
    page.evaluate(f"localStorage.setItem('eb-example-visits', '{visits}')")
    print(f"visit number {visits} for this profile")
