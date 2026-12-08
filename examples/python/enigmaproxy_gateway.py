"""Build an EnigmaProxy gateway proxy with country and sticky-session targeting.

    python enigmaproxy_gateway.py --product residential --username USER --country us

The password is read from the ENIGMAPROXY_PASSWORD environment variable or prompted,
never taken from the command line. Host, port and username syntax come from EnigmaProxy's
published documentation (spec/enigmaproxy/gateways.json).
Proxies: https://enigmaproxy.net/?tracking=enigmabrowser
"""

import argparse
import getpass
import os

from enigmabrowser import launch
from enigmabrowser.providers import EnigmaProxyProvider, GatewayOptions

parser = argparse.ArgumentParser()
parser.add_argument("--product", required=True, choices=["budget_residential", "residential", "unlimited_isp", "datacenter"])
parser.add_argument("--username", required=True)
parser.add_argument("--country")
parser.add_argument("--session", default="auto", help="sticky session id, or 'auto'")
parser.add_argument("--open", action="store_true", help="launch a browser through the proxy and print the page title")
args = parser.parse_args()

password = os.environ.get("ENIGMAPROXY_PASSWORD") or getpass.getpass("EnigmaProxy proxy password: ")
proxy = EnigmaProxyProvider().build_proxy(GatewayOptions(
    product=args.product, username=args.username, password=password,
    country=args.country, session=args.session,
))
print("proxy:", proxy.redacted())

if args.open:
    with launch(proxy=proxy) as browser:
        page = browser.new_page()
        page.goto("https://example.com")
        print("title:", page.title())
