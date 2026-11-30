from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from letterboxd_mcp.config import Settings
from letterboxd_mcp.tmdb import TMDB
from letterboxd_mcp.tools import read_export
from letterboxd_mcp.tools import watchlist as watchlist_tools
from letterboxd_mcp.tools.activity import get_recent_activity
from letterboxd_mcp.tools.taste import analyze_taste

ENVELOPE_KEYS = {"success", "data", "error", "metadata"}


@pytest.mark.anyio
async def test_success_envelope_shape(settings: Settings, cache) -> None:
    response = await analyze_taste(settings, cache)
    assert set(response) == ENVELOPE_KEYS
    assert response["success"] is True
    assert response["error"] is None
    assert response["metadata"]["source"] == "local_export"
    assert json.dumps(response)  # must stay JSON-serialisable for the MCP layer


@pytest.mark.anyio
async def test_missing_export_returns_error_envelope(cache) -> None:
    settings = Settings(export_dir=Path("/nonexistent-out"), cache_dir=Path("/nonexistent-cache"))
    response = await analyze_taste(settings, cache)
    assert response["success"] is False
    assert response["error"]["code"] == "INVALID_PROFILE"
    assert "Traceback" not in json.dumps(response)


@pytest.mark.anyio
async def test_unexpected_error_is_wrapped(settings: Settings, cache, monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(watchlist_tools, "read_export", boom)
    response = await watchlist_tools.get_watchlist(settings, cache, TMDB(None, cache))
    assert response["success"] is False
    assert response["error"]["code"] == "INTERNAL_ERROR"
    assert "kaboom" not in json.dumps(response)


@pytest.mark.anyio
async def test_recent_activity_needs_a_username(cache) -> None:
    settings = Settings(export_dir=Path("/nonexistent-out"), cache_dir=Path("/nonexistent-cache"))
    response = await get_recent_activity(settings, cache)
    assert response["error"]["code"] == "INVALID_ARGUMENT"


@pytest.mark.anyio
async def test_export_cache_invalidates_on_file_change(tmp_path: Path, cache) -> None:
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    watched = export_dir / "watched.csv"
    watched.write_text("Date,Name,Year\n2024-01-01,Heat,1995\n", encoding="utf-8")
    local = Settings(
        export_dir=tmp_path / "out", cache_dir=tmp_path / "cache", profiles={"default": export_dir}
    )

    first, cached_before = read_export(local, cache)
    second, cached_after = read_export(local, cache)
    assert cached_before is False and cached_after is True
    assert len(first.file("watched")) == 1 and len(second.file("watched")) == 1

    watched.write_text("Date,Name,Year\n2024-01-01,Heat,1995\n2024-01-02,Stalker,1979\n", encoding="utf-8")
    os.utime(watched, (0, 0))  # force a different mtime even on coarse filesystems

    third, cached_changed = read_export(local, cache)
    assert cached_changed is False
    assert len(third.file("watched")) == 2


def test_corrupt_cache_is_recreated(tmp_path: Path) -> None:
    from letterboxd_mcp.cache import Cache

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / "cache.sqlite3").write_bytes(b"this is not a database")

    cache = Cache(cache_dir)
    assert cache.enabled is True
    cache.set("k", {"value": 1}, 60)
    assert cache.get("k") == {"value": 1}


def test_cache_schema_mismatch_rebuilds(tmp_path: Path) -> None:
    import sqlite3

    from letterboxd_mcp.cache import Cache

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    conn = sqlite3.connect(cache_dir / "cache.sqlite3")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires REAL NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', '0')")
    conn.commit()
    conn.close()

    cache = Cache(cache_dir)
    assert cache.enabled is True
    cache.set("k", {"value": 1}, 60)
    assert cache.get("k") == {"value": 1}


def test_cache_corrupted_expires_is_non_fatal(tmp_path: Path) -> None:
    import sqlite3

    from letterboxd_mcp.cache import Cache

    cache = Cache(tmp_path / "cache")
    conn = sqlite3.connect(cache.path)
    conn.execute("INSERT INTO kv(key, value, expires) VALUES ('bad', '{\"x\": 1}', 'not-a-float')")
    conn.commit()
    conn.close()

    assert cache.get("bad") is None
