"""Open a page in an ephemeral EnigmaBrowser and print its title.

    python basic.py [URL] [--proxy PROXY_URL]

The temporary profile is deleted when the browser closes.
"""

import argparse

from enigmabrowser import launch

parser = argparse.ArgumentParser()
parser.add_argument("url", nargs="?", default="https://example.com")
parser.add_argument("--proxy", help="e.g. http://user:pass@host:port or socks5://user:pass@host:port")
args = parser.parse_args()

with launch(proxy=args.proxy) as browser:
    page = browser.new_page()
    page.goto(args.url)
    print(f"title: {page.title()!r}")
    print(f"browser: {browser.version}")
    usage = browser.resource_usage()
    if usage:
        print(f"processes: {usage['processes']}, memory: {usage['rss_bytes'] / 2**20:.0f} MiB")
