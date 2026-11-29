from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from letterboxd_mcp import errors
from letterboxd_mcp.errors import ToolError
from letterboxd_mcp.tmdb import TMDB

SEARCH = "https://api.themoviedb.org/3/search/movie"
DETAIL = "https://api.themoviedb.org/3/movie/949"

HEAT_SEARCH: dict[str, Any] = {
    "results": [{"id": 949, "title": "Heat", "release_date": "1995-12-15"}]
}
HEAT_DETAILS: dict[str, Any] = {
    "id": 949,
    "title": "Heat",
    "original_title": "Heat",
    "release_date": "1995-12-15",
    "runtime": 170,
    "genres": [{"name": "Crime"}, {"name": "Thriller"}],
}


@pytest.mark.anyio
@respx.mock
async def test_enriches_a_film(cache) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=HEAT_SEARCH))
    respx.get(DETAIL).mock(return_value=httpx.Response(200, json=HEAT_DETAILS))

    records, failures, from_cache = await TMDB("test-key", cache).enrich_many([("Heat", 1995)])

    record = records["heat:1995"]
    assert record["tmdb_id"] == 949
    assert record["runtime"] == 170
    assert record["genres"] == ["Crime", "Thriller"]
    assert failures == []
    assert from_cache is False


@pytest.mark.anyio
@respx.mock
async def test_results_are_cached(cache) -> None:
    search = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=HEAT_SEARCH))
    respx.get(DETAIL).mock(return_value=httpx.Response(200, json=HEAT_DETAILS))
    client = TMDB("test-key", cache)

    await client.enrich_many([("Heat", 1995)])
    records, _, from_cache = await client.enrich_many([("heat", 1995)])

    assert search.call_count == 1
    assert from_cache is True
    assert records["heat:1995"]["tmdb_id"] == 949


@pytest.mark.anyio
@respx.mock
async def test_missing_film_is_not_an_error(cache) -> None:
    search = respx.get(SEARCH).mock(return_value=httpx.Response(200, json={"results": []}))
    client = TMDB("test-key", cache)

    records, failures, _ = await client.enrich_many([("Nonexistent Film", 2024)])
    assert records == {}
    assert failures == []

    await client.enrich_many([("Nonexistent Film", 2024)])
    assert search.call_count == 1  # the miss is cached too


@pytest.mark.anyio
@respx.mock
async def test_rate_limit_is_retried(cache) -> None:
    search = respx.get(SEARCH).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json=HEAT_SEARCH),
        ]
    )
    respx.get(DETAIL).mock(return_value=httpx.Response(200, json=HEAT_DETAILS))

    records, failures, _ = await TMDB("test-key", cache).enrich_many([("Heat", 1995)])
    assert search.call_count == 2
    assert failures == []
    assert records["heat:1995"]["tmdb_id"] == 949


@pytest.mark.anyio
@respx.mock
async def test_persistent_rate_limit_is_reported(cache) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(429, headers={"Retry-After": "0"}))
    with pytest.raises(ToolError) as excinfo:
        await TMDB("test-key", cache).enrich_many([("Heat", 1995)])
    assert excinfo.value.code == errors.TMDB_RATE_LIMITED


@pytest.mark.anyio
@respx.mock
async def test_network_error_is_reported(cache) -> None:
    respx.get(SEARCH).mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(ToolError) as excinfo:
        await TMDB("test-key", cache).enrich_many([("Heat", 1995)])
    assert excinfo.value.code == errors.TMDB_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_timeout_is_reported(cache) -> None:
    respx.get(SEARCH).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ToolError) as excinfo:
        await TMDB("test-key", cache).enrich_many([("Heat", 1995)])
    assert excinfo.value.code == errors.TMDB_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_bad_key_fails_loudly(cache) -> None:
    # Every lookup rejected: this must surface as an error, not as a successful empty result.
    respx.get(SEARCH).mock(return_value=httpx.Response(401, json={"status_message": "no"}))
    with pytest.raises(ToolError) as excinfo:
        await TMDB("bad-key", cache).enrich_many([("Heat", 1995)])
    assert excinfo.value.code == errors.TMDB_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_partial_failure_is_reported_not_raised(cache) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "Heat" in str(request.url):
            return httpx.Response(200, json=HEAT_SEARCH)
        return httpx.Response(429, headers={"Retry-After": "0"})

    respx.get(SEARCH).mock(side_effect=handler)
    respx.get(DETAIL).mock(return_value=httpx.Response(200, json=HEAT_DETAILS))

    records, failures, _ = await TMDB("test-key", cache).enrich_many(
        [("Heat", 1995), ("Broken Film", 2024)]
    )
    assert records["heat:1995"]["tmdb_id"] == 949
    assert failures[0]["code"] == errors.TMDB_RATE_LIMITED


@pytest.mark.anyio
@respx.mock
async def test_failed_details_are_not_cached(cache) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=HEAT_SEARCH))
    detail = respx.get(DETAIL).mock(return_value=httpx.Response(401))
    client = TMDB("test-key", cache)

    records, _, _ = await client.enrich_many([("Heat", 1995)])
    assert records["heat:1995"]["runtime"] is None
    assert detail.call_count == 1

    await client.enrich_many([("Heat", 1995)])
    assert detail.call_count == 2  # a runtime-less record must not be served for 30 days


@pytest.mark.anyio
async def test_missing_key_is_explicit(cache) -> None:
    with pytest.raises(ToolError) as excinfo:
        await TMDB(None, cache).enrich_many([("Heat", 1995)])
    assert excinfo.value.code == errors.TMDB_UNAVAILABLE
