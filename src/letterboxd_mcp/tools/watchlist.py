"""get_watchlist / filter_watchlist / compare_watchlists."""

from __future__ import annotations

import asyncio
from typing import Any

from .. import errors
from ..cache import Cache
from ..config import Settings
from ..errors import ToolError
from ..tmdb import TMDB
from ..watchlists import compare_watchlists as compare_core
from ..watchlists import filter_watchlist as filter_core
from ..watchlists import watchlist_rows
from . import read_export, tool

LOCAL_SNAPSHOT_NOTE = "Local export snapshot, not live Letterboxd data; see export_modified"


@tool("get_watchlist")
async def get_watchlist(
    settings: Settings, cache: Cache, tmdb: TMDB, *, username: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = "default" if username in (None, "", "default") else username
    export, cached = await asyncio.to_thread(read_export, settings, cache, profile)
    rows = watchlist_rows(export)
    return (
        {"movies": rows, "count": len(rows)},
        {**export.meta(), "cached": cached, "notes": [LOCAL_SNAPSHOT_NOTE]},
    )


@tool("filter_watchlist")
async def filter_watchlist(
    settings: Settings,
    cache: Cache,
    tmdb: TMDB,
    *,
    username: str | None = None,
    max_runtime: int | None = None,
    min_year: int | None = None,
    max_year: int | None = None,
    genres: list[str] | None = None,
    limit: int = 50,
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = "default" if username in (None, "", "default") else username
    export, cached = await asyncio.to_thread(read_export, settings, cache, profile)
    data, metadata = await filter_core(
        export,
        tmdb,
        max_runtime=max_runtime,
        min_year=min_year,
        max_year=max_year,
        genres=genres,
        limit=limit,
    )
    return data, {**export.meta(), **metadata, "cached": cached or metadata.get("cached", False)}


@tool("compare_watchlists")
async def compare_watchlists(
    settings: Settings, cache: Cache, tmdb: TMDB, *, user1: str, user2: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not user1 or not user2:
        raise ToolError(errors.INVALID_ARGUMENT, "user1 and user2 must be configured profile names")
    first, _ = await asyncio.to_thread(read_export, settings, cache, user1)
    second, _ = await asyncio.to_thread(read_export, settings, cache, user2)
    data = compare_core(first, second)
    return data, {"notes": [LOCAL_SNAPSHOT_NOTE]}
