from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
import respx

from letterboxd_mcp import errors
from letterboxd_mcp.config import Settings
from letterboxd_mcp.csv_parser import load_export
from letterboxd_mcp.errors import ToolError
from letterboxd_mcp.tmdb import TMDB
from letterboxd_mcp.tools import read_export
from letterboxd_mcp.tools.watchlist import get_watchlist
from letterboxd_mcp.watchlists import compare_watchlists, filter_watchlist, watchlist_rows


def test_watchlist_rows(fixtures: Path) -> None:
    rows = watchlist_rows(load_export(fixtures))
    assert len(rows) == 3
    assert rows[0] == {
        "title": "Parasite",
        "year": 2019,
        "letterboxd_uri": "https://boxd.it/w1",
        "tmdb_id": None,
        "position": 1,
    }


@pytest.mark.anyio
async def test_filter_by_year_without_tmdb(settings: Settings, cache) -> None:
    export, _ = read_export(settings, cache)
    data, metadata = await filter_watchlist(
        export, TMDB(None, cache), max_year=1985, limit=10
    )
    assert data["checked"] == 2
    assert {movie["title"] for movie in data["movies"]} == {"Possession", "Stalker"}
    assert data["metadata_required"] is False
    assert metadata["partial"] is False


@pytest.mark.anyio
async def test_filter_by_runtime_without_key_fails(settings: Settings, cache) -> None:
    export, _ = read_export(settings, cache)
    with pytest.raises(ToolError) as excinfo:
        await filter_watchlist(export, TMDB(None, cache), max_runtime=120)
    assert excinfo.value.code == errors.TMDB_UNAVAILABLE


def test_compares_two_profiles(fixtures: Path) -> None:
    result = compare_watchlists(load_export(fixtures), load_export(fixtures / "friend"))
    assert result["counts"] == {
        "shared": 2,
        "only_first": 1,
        "only_second": 1,
        "first_total": 3,
        "second_total": 3,
        "ambiguous": 0,
    }
    assert {movie["title"] for movie in result["shared"]} == {"Parasite", "Possession"}
    assert result["only_first"][0]["title"] == "Stalker"
    assert result["only_second"][0]["title"] == "The Thing"
    assert result["sources"]["first"]["file"] == "fixtures"


def test_missing_profile_is_rejected(settings: Settings, cache) -> None:
    with pytest.raises(ToolError) as excinfo:
        read_export(settings, cache, "nobody")
    assert excinfo.value.code == errors.INVALID_PROFILE


@pytest.mark.anyio
async def test_get_watchlist_envelope_and_cache(settings: Settings, cache) -> None:
    tmdb = TMDB(None, cache)
    first = await get_watchlist(settings, cache, tmdb)
    assert first["success"] is True
    assert first["data"]["count"] == 3
    assert first["metadata"]["cached"] is False
    assert first["metadata"]["files"]
    assert "not live" in first["metadata"]["notes"][0]

    second = await get_watchlist(settings, cache, tmdb)
    assert second["metadata"]["cached"] is True


@pytest.mark.anyio
async def test_unconfigured_export_returns_error_envelope(cache) -> None:
    settings = Settings(export_dir=Path("/nonexistent-out"), cache_dir=Path("/nonexistent-cache"))
    response = await get_watchlist(settings, cache, TMDB(None, cache))
    assert response["success"] is False
    assert response["error"]["code"] == errors.INVALID_PROFILE
    assert response["data"] is None


@pytest.mark.anyio
@respx.mock
async def test_filter_is_marked_partial_when_films_are_unmatched(settings: Settings, cache) -> None:
    export, _ = await asyncio.to_thread(read_export, settings, cache)
    respx.get("https://api.themoviedb.org/3/search/movie").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    data, metadata = await filter_watchlist(
        export, TMDB("test-key", cache), max_runtime=150, limit=10
    )
    assert data["matched"] == 0
    assert data["unenriched"] == 3
    assert metadata["partial"] is True
    assert metadata["notes"]
