"""SQLite-backed store for profiles, saved proxies and the activity log.

The database (``<home>/enigmabrowser.db``) is shared with the Desktop Manager.
Proxy passwords live in the OS credential store (:mod:`enigmabrowser.secrets`),
never in the database. Profile browsing data lives in
``<home>/profiles/<profile-id>/user-data``.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Optional

from . import paths, secrets
from .errors import ProfileError, ProfileNotFoundError, ProxyError
from .proxy import ProxyConfig, ProxyLike, parse_proxy
from .settings import ProfileSettings

SCHEMA_VERSION = 1
EXPORT_FORMAT = "enigmabrowser.profile"
_NAME_RE = re.compile(r"^[^\x00-\x1f/\\]{1,64}$")
SORT_KEYS = {"name": "name COLLATE NOCASE", "created": "created_at DESC", "updated": "updated_at DESC",
             "last_launched": "last_launched_at IS NULL, last_launched_at DESC"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _schema_sql() -> str:
    return resources.files("enigmabrowser").joinpath("data/schema.sql").read_text(encoding="utf-8")


def _validate_name(name: str, what: str = "profile") -> str:
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        raise ProfileError(f"invalid {what} name {name!r}: 1-64 characters, no slashes or control characters")
    return name


def _validate_tags(tags: Iterable[str]) -> list[str]:
    result = []
    for tag in tags:
        tag = str(tag).strip()
        if not tag:
            continue
        if len(tag) > 32 or any(ord(c) < 32 for c in tag):
            raise ProfileError(f"invalid tag {tag!r}")
        if tag not in result:
            result.append(tag)
    return result


@dataclass
class Profile:
    id: str
    name: str
    folder: str = ""
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    proxy_id: Optional[str] = None
    settings: ProfileSettings = field(default_factory=ProfileSettings)
    created_at: str = ""
    updated_at: str = ""
    last_launched_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "folder": self.folder, "tags": list(self.tags),
            "notes": self.notes, "proxy_id": self.proxy_id, "settings": self.settings.to_dict(),
            "created_at": self.created_at, "updated_at": self.updated_at,
            "last_launched_at": self.last_launched_at,
        }


@dataclass
class ProxyRecord:
    id: str
    name: str
    scheme: str
    host: str
    port: int
    username: Optional[str]
    has_password: bool
    provider: Optional[str]
    provider_meta: dict[str, Any]
    created_at: str
    updated_at: str

    @property
    def server(self) -> str:
        return ProxyConfig(self.scheme, self.host, self.port).server

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "scheme": self.scheme, "host": self.host, "port": self.port,
                "server": self.server, "username": self.username, "has_password": self.has_password,
                "provider": self.provider, "provider_meta": self.provider_meta,
                "created_at": self.created_at, "updated_at": self.updated_at}


class ProfileStore:
    """Profile, proxy and activity storage. Safe for concurrent processes (WAL)."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else paths.database_path()
        paths.ensure_dir(self.db_path.parent)
        self._conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA busy_timeout = 10000")
        self._migrate()

    # ----------------------------------------------------------------- plumbing
    def _migrate(self) -> None:
        self._conn.executescript(_schema_sql())
        row = self._conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            self._conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif int(row["value"]) > SCHEMA_VERSION:
            raise ProfileError(
                f"database schema version {row['value']} is newer than this SDK supports ({SCHEMA_VERSION})",
                hint="upgrade the enigmabrowser package",
            )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> ProfileStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ----------------------------------------------------------------- profiles
    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> Profile:
        return Profile(
            id=row["id"], name=row["name"], folder=row["folder"], tags=json.loads(row["tags"]),
            notes=row["notes"], proxy_id=row["proxy_id"],
            settings=ProfileSettings.from_dict(json.loads(row["settings"])),
            created_at=row["created_at"], updated_at=row["updated_at"],
            last_launched_at=row["last_launched_at"],
        )

    def profile_dir(self, profile: Profile) -> Path:
        return paths.profiles_dir() / profile.id

    def user_data_dir(self, profile: Profile) -> Path:
        return self.profile_dir(profile) / "user-data"

    def create_profile(self, name: str, *, folder: str = "", tags: Iterable[str] = (), notes: str = "",
                       proxy_id: Optional[str] = None, settings: Optional[ProfileSettings | dict] = None) -> Profile:
        name = _validate_name(name)
        if isinstance(settings, dict):
            settings = ProfileSettings.from_dict(settings)
        settings = (settings or ProfileSettings()).validate()
        if proxy_id is not None:
            self.get_proxy(proxy_id)
        now = _now()
        profile = Profile(id=str(uuid.uuid4()), name=name, folder=folder.strip(), tags=_validate_tags(tags),
                          notes=notes, proxy_id=proxy_id, settings=settings, created_at=now, updated_at=now)
        try:
            self._conn.execute(
                "INSERT INTO profiles(id, name, folder, tags, notes, proxy_id, settings, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (profile.id, profile.name, profile.folder, json.dumps(profile.tags), profile.notes,
                 profile.proxy_id, json.dumps(settings.to_dict()), now, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ProfileError(f"a profile named {name!r} already exists") from exc
        paths.ensure_dir(self.user_data_dir(profile))
        self.log("info", "profile", f"created profile {name}", profile.id)
        return profile

    def get_profile(self, name_or_id: str) -> Profile:
        row = self._conn.execute("SELECT * FROM profiles WHERE id = ? OR name = ?", (name_or_id, name_or_id)).fetchone()
        if row is None:
            raise ProfileNotFoundError(f"profile {name_or_id!r} not found")
        return self._row_to_profile(row)

    def list_profiles(self, *, search: Optional[str] = None, folder: Optional[str] = None,
                      tag: Optional[str] = None, sort: str = "name") -> list[Profile]:
        if sort not in SORT_KEYS:
            raise ProfileError(f"invalid sort {sort!r}; expected one of {sorted(SORT_KEYS)}")
        clauses, params = [], []
        if search:
            clauses.append("(name LIKE ? ESCAPE '\\' OR notes LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\')")
            escaped = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [escaped, escaped, escaped]
        if folder is not None:
            clauses.append("folder = ?")
            params.append(folder)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        # Only constant clause fragments and whitelisted ORDER BY keys are interpolated; values are bound.
        sql = f"SELECT * FROM profiles {where} ORDER BY {SORT_KEYS[sort]}"  # noqa: S608
        rows = self._conn.execute(sql, params).fetchall()
        profiles = [self._row_to_profile(r) for r in rows]
        if tag:
            profiles = [p for p in profiles if tag in p.tags]
        return profiles

    def update_profile(self, name_or_id: str, **changes: Any) -> Profile:
        profile = self.get_profile(name_or_id)
        allowed = {"name", "folder", "tags", "notes", "proxy_id", "settings"}
        unknown = set(changes) - allowed
        if unknown:
            raise ProfileError(f"cannot update fields {sorted(unknown)}")
        if "name" in changes:
            profile.name = _validate_name(changes["name"])
        if "folder" in changes:
            profile.folder = str(changes["folder"]).strip()
        if "tags" in changes:
            profile.tags = _validate_tags(changes["tags"])
        if "notes" in changes:
            profile.notes = str(changes["notes"])
        if "proxy_id" in changes:
            if changes["proxy_id"] is not None:
                self.get_proxy(changes["proxy_id"])
            profile.proxy_id = changes["proxy_id"]
        if "settings" in changes:
            new = changes["settings"]
            if isinstance(new, dict):
                merged = {**profile.settings.to_dict(), **new}
                new = ProfileSettings.from_dict(merged)
            profile.settings = new.validate()
        profile.updated_at = _now()
        try:
            self._conn.execute(
                "UPDATE profiles SET name=?, folder=?, tags=?, notes=?, proxy_id=?, settings=?, updated_at=? WHERE id=?",
                (profile.name, profile.folder, json.dumps(profile.tags), profile.notes, profile.proxy_id,
                 json.dumps(profile.settings.to_dict()), profile.updated_at, profile.id),
            )
        except sqlite3.IntegrityError as exc:
            raise ProfileError(f"a profile named {profile.name!r} already exists") from exc
        self.log("info", "profile", f"updated profile {profile.name} ({', '.join(sorted(changes))})", profile.id)
        return profile

    def duplicate_profile(self, name_or_id: str, new_name: str, *, copy_data: bool = False) -> Profile:
        source = self.get_profile(name_or_id)
        clone = self.create_profile(new_name, folder=source.folder, tags=source.tags, notes=source.notes,
                                    proxy_id=source.proxy_id, settings=ProfileSettings.from_dict(source.settings.to_dict()))
        if copy_data:
            src_dir = self.user_data_dir(source)
            if src_dir.exists():
                dst = self.user_data_dir(clone)
                shutil.rmtree(dst, ignore_errors=True)
                shutil.copytree(src_dir, dst, ignore=shutil.ignore_patterns(
                    "Singleton*", "lockfile", "*.lock", "DevToolsActivePort", "Crashpad"))
        self.log("info", "profile", f"duplicated profile {source.name} as {clone.name}"
                 f"{' with browsing data' if copy_data else ''}", clone.id)
        return clone

    def delete_profile(self, name_or_id: str, *, delete_data: bool = True) -> Profile:
        profile = self.get_profile(name_or_id)
        from .processes import profile_in_use  # local import: avoid cycle

        if profile_in_use(profile.id):
            raise ProfileError(f"profile {profile.name!r} is running; stop it before deleting")
        self._conn.execute("DELETE FROM profiles WHERE id = ?", (profile.id,))
        if delete_data:
            shutil.rmtree(self.profile_dir(profile), ignore_errors=True)
        self.log("info", "profile", f"deleted profile {profile.name}", profile.id)
        return profile

    def mark_launched(self, profile_id: str) -> None:
        self._conn.execute("UPDATE profiles SET last_launched_at = ? WHERE id = ?", (_now(), profile_id))

    def folders(self) -> list[str]:
        return [r[0] for r in self._conn.execute("SELECT DISTINCT folder FROM profiles WHERE folder != '' ORDER BY folder")]

    # ----------------------------------------------------------- import/export
    def export_profile(self, name_or_id: str) -> dict[str, Any]:
        """Export configuration only: no cookies, history or secrets."""
        profile = self.get_profile(name_or_id)
        proxy = None
        if profile.proxy_id:
            rec = self.get_proxy(profile.proxy_id)
            proxy = {"name": rec.name, "scheme": rec.scheme, "host": rec.host, "port": rec.port,
                     "username": rec.username, "provider": rec.provider, "provider_meta": rec.provider_meta}
        return {
            "format": EXPORT_FORMAT, "version": 1,
            "profile": {"name": profile.name, "folder": profile.folder, "tags": profile.tags,
                        "notes": profile.notes, "settings": profile.settings.to_dict()},
            "proxy": proxy,
        }

    def import_profile(self, data: dict[str, Any], *, name: Optional[str] = None) -> Profile:
        if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT or data.get("version") != 1:
            raise ProfileError("not an EnigmaBrowser profile export (format/version mismatch)")
        body = data.get("profile") or {}
        proxy_id = None
        if data.get("proxy"):
            p = data["proxy"]
            try:
                cfg = ProxyConfig(scheme=p["scheme"], host=p["host"], port=int(p["port"]), username=p.get("username"))
            except (KeyError, TypeError, ValueError) as exc:
                raise ProfileError(f"invalid proxy in profile export: {exc}") from None
            proxy_name = _validate_name(p.get("name") or cfg.server, "proxy")
            existing = [r for r in self.list_proxies() if r.name == proxy_name]
            proxy_id = existing[0].id if existing else self.add_proxy(
                proxy_name, cfg, provider=p.get("provider"), provider_meta=p.get("provider_meta") or {}).id
        return self.create_profile(name or body.get("name", ""), folder=body.get("folder", ""),
                                   tags=body.get("tags", []), notes=body.get("notes", ""),
                                   proxy_id=proxy_id, settings=ProfileSettings.from_dict(body.get("settings")))

    # ------------------------------------------------------------------ proxies
    @staticmethod
    def _row_to_proxy(row: sqlite3.Row) -> ProxyRecord:
        return ProxyRecord(id=row["id"], name=row["name"], scheme=row["scheme"], host=row["host"], port=row["port"],
                           username=row["username"], has_password=bool(row["has_password"]),
                           provider=row["provider"], provider_meta=json.loads(row["provider_meta"]),
                           created_at=row["created_at"], updated_at=row["updated_at"])

    def add_proxy(self, name: str, proxy: ProxyLike, *, provider: Optional[str] = None,
                  provider_meta: Optional[dict[str, Any]] = None) -> ProxyRecord:
        cfg = parse_proxy(proxy)
        name = _validate_name(name, "proxy")
        proxy_id = str(uuid.uuid4())
        now = _now()
        if cfg.password:
            secrets.set_secret(secrets.proxy_secret_key(proxy_id), cfg.password)
        self._conn.execute(
            "INSERT INTO proxies(id, name, scheme, host, port, username, has_password, provider, provider_meta,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (proxy_id, name, cfg.scheme, cfg.host, cfg.port, cfg.username, int(bool(cfg.password)), provider,
             json.dumps(provider_meta or {}), now, now),
        )
        self.log("info", "proxy", f"saved proxy {name} ({cfg.server})")
        return self.get_proxy(proxy_id)

    def get_proxy(self, id_or_name: str) -> ProxyRecord:
        row = self._conn.execute("SELECT * FROM proxies WHERE id = ? OR name = ?", (id_or_name, id_or_name)).fetchone()
        if row is None:
            raise ProxyError(f"saved proxy {id_or_name!r} not found")
        return self._row_to_proxy(row)

    def list_proxies(self) -> list[ProxyRecord]:
        return [self._row_to_proxy(r) for r in self._conn.execute("SELECT * FROM proxies ORDER BY name COLLATE NOCASE")]

    def delete_proxy(self, id_or_name: str) -> ProxyRecord:
        rec = self.get_proxy(id_or_name)
        self._conn.execute("DELETE FROM proxies WHERE id = ?", (rec.id,))
        if rec.has_password:
            secrets.delete_secret(secrets.proxy_secret_key(rec.id))
        self.log("info", "proxy", f"deleted proxy {rec.name}")
        return rec

    def resolve_proxy(self, id_or_name: str) -> ProxyConfig:
        """Return the full proxy configuration including the password from the OS store."""
        rec = self.get_proxy(id_or_name)
        password = None
        if rec.has_password:
            password = secrets.get_secret(secrets.proxy_secret_key(rec.id))
            if password is None:
                raise ProxyError(f"password for proxy {rec.name!r} is missing from the credential store")
        return ProxyConfig(scheme=rec.scheme, host=rec.host, port=rec.port, username=rec.username, password=password)

    # ----------------------------------------------------------------- activity
    def log(self, level: str, category: str, message: str, profile_id: Optional[str] = None,
            source: str = "sdk") -> None:
        self._conn.execute(
            "INSERT INTO activity_log(ts, level, category, message, profile_id, source) VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), level, category, message[:2000], profile_id, source),
        )

    def recent_activity(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]
