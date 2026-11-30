"""Small SQLite key/value cache with TTL. Never fatal: a broken cache degrades to no cache."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1


class _SchemaMismatch(Exception):
    """The on-disk cache was written by another schema version."""


class Cache:
    def __init__(self, directory: Path | str, *, enabled: bool = True) -> None:
        self.path = Path(directory).expanduser() / "cache.sqlite3"
        self.enabled = enabled
        self._warned = False
        if self.enabled:
            self._init()

    # -- internals ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _exec(self, sql: str, params: tuple = ()) -> None:
        conn = self._connect()
        try:
            with conn:
                conn.execute(sql, params)
        finally:
            conn.close()

    def _drop(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(f"{self.path}{suffix}").unlink(missing_ok=True)
            except OSError:
                pass

    def _init(self) -> None:
        for _ in range(2):
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                conn = self._connect()
                try:
                    with conn:
                        conn.execute(
                            "CREATE TABLE IF NOT EXISTS meta "
                            "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                        )
                        conn.execute(
                            "CREATE TABLE IF NOT EXISTS kv ("
                            "key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL NOT NULL)"
                        )
                        row = conn.execute(
                            "SELECT value FROM meta WHERE key = 'schema_version'"
                        ).fetchone()
                        if row is not None and row[0] != str(SCHEMA_VERSION):
                            raise _SchemaMismatch(row[0])
                        conn.execute(
                            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)",
                            (str(SCHEMA_VERSION),),
                        )
                finally:
                    conn.close()
                return
            except _SchemaMismatch as exc:
                log.warning("cache schema %s != %s, rebuilding", exc, SCHEMA_VERSION)
                self._drop()
            except sqlite3.DatabaseError as exc:
                log.warning("cache unusable (%s), recreating", type(exc).__name__)
                self._drop()
            except OSError as exc:
                log.warning(
                    "cache directory unavailable (%s), running without cache", type(exc).__name__
                )
                self.enabled = False
                return
        self.enabled = False

    def _degrade(self, exc: Exception) -> None:
        if not self._warned:
            log.warning("cache error (%s); continuing without cached values", type(exc).__name__)
            self._warned = True

    # -- public ------------------------------------------------------------

    def get(self, key: str) -> Any | None:
        if not self.enabled:
            return None
        try:
            conn = self._connect()
            try:
                row = conn.execute("SELECT value, expires FROM kv WHERE key = ?", (key,)).fetchone()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            self._degrade(exc)
            return None
        if row is None:
            return None
        value, expires = row
        try:
            expired = float(expires) < time.time()
        except (TypeError, ValueError):
            self.delete(key)
            return None
        if expired:
            self.delete(key)
            return None
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        if not self.enabled:
            return
        try:
            self._exec(
                "INSERT OR REPLACE INTO kv(key, value, expires) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), time.time() + ttl_seconds),
            )
        except (sqlite3.Error, TypeError, ValueError) as exc:
            self._degrade(exc)

    def delete(self, key: str) -> None:
        if not self.enabled:
            return
        try:
            self._exec("DELETE FROM kv WHERE key = ?", (key,))
        except sqlite3.Error as exc:
            self._degrade(exc)

    def invalidate_prefix(self, prefix: str) -> None:
        """Drop every key starting with prefix; LIKE wildcards in the prefix are escaped."""
        if not self.enabled:
            return
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        try:
            self._exec("DELETE FROM kv WHERE key LIKE ? ESCAPE '\\'", (escaped + "%",))
        except sqlite3.Error as exc:
            self._degrade(exc)
