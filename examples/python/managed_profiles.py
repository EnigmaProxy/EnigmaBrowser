"""Create a managed profile with a saved proxy, launch it, then clean up.

    python managed_profiles.py PROXY_URL

The proxy password goes to the OS credential store, never to the database. Set
ENIGMABROWSER_HOME to a scratch directory to keep this away from your real profiles.
"""

import sys

from enigmabrowser import ProfileSettings, ProfileStore, launch_persistent_context

proxy_url = sys.argv[1] if len(sys.argv) > 1 else None

store = ProfileStore()
try:
    proxy = store.add_proxy("example-proxy", proxy_url) if proxy_url else None
    profile = store.create_profile(
        "example-profile", folder="examples", tags=["demo"], proxy_id=proxy.id if proxy else None,
        settings=ProfileSettings(locale="de-DE", timezone_id="Europe/Berlin",
                                 viewport={"width": 1280, "height": 800}),
    )
    print(f"created {profile.name} ({profile.id})")

    with launch_persistent_context(profile="example-profile", store=store) as ctx:
        page = ctx.page()
        page.goto("about:blank")
        print("navigator.language:", page.evaluate("navigator.language"))
        print("time zone:", page.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone"))
        print("viewport:", page.viewport_size)

    for p in store.list_profiles(tag="demo"):
        print("listed:", p.name, p.folder, p.tags)
finally:
    for name in ("example-profile",):
        try:
            store.delete_profile(name)
        except Exception as exc:  # noqa: BLE001 - example cleanup, report and continue
            print(f"cleanup: {exc}")
    if proxy_url:
        store.delete_proxy("example-proxy")
    store.close()
