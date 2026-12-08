# Runtime layout

All EnigmaBrowser components (the Python SDK and CLI, the Node.js SDK, and the Desktop Manager through its CLI
sidecar) share one data directory. That is why a profile created in the desktop app can be launched from Python, and a
runtime installed by one SDK is used by the other.

## Data directory

| OS | Default |
| --- | --- |
| Windows | `%LOCALAPPDATA%\EnigmaBrowser` |
| macOS | `~/Library/Application Support/EnigmaBrowser` |
| Linux | `$XDG_DATA_HOME/enigmabrowser`, default `~/.local/share/enigmabrowser` |

`ENIGMABROWSER_HOME` overrides it. Directories are created with owner-only permissions on POSIX systems.

```text
<home>/
├── config.json                 user configuration (no secrets)
├── enigmabrowser.db            SQLite: profiles, saved proxies (no passwords), activity log
├── browsers/
│   ├── default.json            which installed runtime is the default
│   └── <source>-<version>-<platform>/
│       ├── install.json        source URL, archive SHA-256, executable SHA-256, signature status, install time
│       └── …                   extracted runtime
├── profiles/
│   └── <profile-uuid>/
│       └── user-data/          Chromium user data directory of the managed profile
├── tmp-profiles/               temporary profiles, deleted when their session closes
└── runs/
    └── <run-uuid>.json         one record per running session (owner PID, browser PID, profile id)
```

## Database

The schema is in [`spec/store/schema.sql`](../../spec/store/schema.sql) and is shared by both packages (copied by
`scripts/sync_shared.py`; CI checks the copies). Notes:

* `proxies` has a `has_password` flag; the password is in the credential store under `EnigmaBrowser:proxy:<id>`.
* `profiles.settings` is JSON: `headless`, `locale`, `timezone_id`, `viewport`, `webrtc_policy`,
  `block_third_party_cookies`, `do_not_track`, `permissions`, `args`, `start_url`, `match_proxy_location`, `browser`.
* `activity_log` is a local audit trail of profile and proxy changes and launches. It is never sent anywhere.
* Deleting a proxy sets `proxy_id` to `NULL` in the profiles that used it.

## Credential store entries

| Service name | Account | Content |
| --- | --- | --- |
| `EnigmaBrowser:proxy:<proxy-uuid>` | `enigmabrowser` | Password of a saved proxy |
| `EnigmaBrowser:provider:enigmaproxy:api_key` | `enigmabrowser` | EnigmaProxy API key |

## Run records

A session writes `runs/<run-id>.json` when it starts and removes it when it ends. Records identify processes by
`(pid, create_time)`, so a reused PID is never mistaken for the browser. If the owning process died without cleaning up,
the record is stale: `enigmabrowser cleanup` terminates the orphaned browser and removes the record.
`profiles status` and `profiles stop` read the same records.
