"""Use the EnigmaBrowser runtime and privacy switches from plain Playwright code.

    python playwright_interop.py [PROXY_URL]

Prefer enigmabrowser.launch(): this route skips profile management and the SOCKS5
authentication bridge (authenticated SOCKS5 proxies need launch()).
"""

import sys

from enigmabrowser import resolve_executable
from enigmabrowser.flags import build_args
from enigmabrowser.proxy import parse_proxy
from playwright.sync_api import sync_playwright

proxy = parse_proxy(sys.argv[1]) if len(sys.argv) > 1 else None
launch_options = {"executable_path": str(resolve_executable()), "args": build_args(proxy=proxy)}
if proxy:
    launch_options["proxy"] = proxy.to_playwright()

with sync_playwright() as p:
    browser = p.chromium.launch(**launch_options)
    page = browser.new_page()
    page.goto("about:blank")
    print("user agent:", page.evaluate("navigator.userAgent"))
    browser.close()
