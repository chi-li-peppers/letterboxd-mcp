from __future__ import annotations

import httpx
import pytest
import respx

from letterboxd_mcp import errors
from letterboxd_mcp.errors import ToolError
from letterboxd_mcp.rss import recent_activity

RSS_URL = "https://letterboxd.com/example_user/rss/"


@pytest.mark.anyio
@respx.mock
async def test_parses_entries(cache, fixtures) -> None:
    respx.get(RSS_URL).mock(
        return_value=httpx.Response(200, content=(fixtures / "activity.xml").read_bytes())
    )
    activities, from_cache = await recent_activity("example_user", 10, cache)

    assert from_cache is False
    assert activities[0] == {
        "title": "Heat",
        "year": 1995,
        "type": "watch",
        "rating": 4.0,
        "rewatch": False,
        "date": "2024-01-06",
        "link": "https://letterboxd.com/example_user/film/heat/",
    }
    assert activities[1]["type"] == "review"
    assert activities[1]["rewatch"] is True


@pytest.mark.anyio
@respx.mock
async def test_limit_is_applied(cache, fixtures) -> None:
    respx.get(RSS_URL).mock(
        return_value=httpx.Response(200, content=(fixtures / "activity.xml").read_bytes())
    )
    activities, _ = await recent_activity("example_user", 1, cache)
    assert len(activities) == 1


@pytest.mark.anyio
@respx.mock
async def test_second_call_uses_cache(cache, fixtures) -> None:
    route = respx.get(RSS_URL).mock(
        return_value=httpx.Response(200, content=(fixtures / "activity.xml").read_bytes())
    )
    await recent_activity("example_user", 10, cache)
    activities, from_cache = await recent_activity("example_user", 10, cache)
    assert route.call_count == 1
    assert from_cache is True
    assert len(activities) == 2


@pytest.mark.anyio
@respx.mock
async def test_empty_feed_is_cached(cache) -> None:
    empty = b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title></channel></rss>'
    route = respx.get(RSS_URL).mock(return_value=httpx.Response(200, content=empty))
    activities, _ = await recent_activity("example_user", 10, cache)
    assert activities == []

    cached_again, from_cache = await recent_activity("example_user", 10, cache)
    assert cached_again == []
    assert from_cache is True
    assert route.call_count == 1  # an empty feed is an answer, not a cache miss


@pytest.mark.anyio
@respx.mock
async def test_invalid_feed_raises(cache) -> None:
    respx.get(RSS_URL).mock(return_value=httpx.Response(200, content=b"<html>nope"))
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 10, cache)
    assert excinfo.value.code == errors.RSS_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_missing_profile_raises(cache) -> None:
    respx.get(RSS_URL).mock(return_value=httpx.Response(404))
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 10, cache)
    assert excinfo.value.code == errors.RSS_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_server_error_raises(cache) -> None:
    respx.get(RSS_URL).mock(return_value=httpx.Response(403))
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 10, cache)
    assert excinfo.value.code == errors.RSS_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_network_error_raises(cache) -> None:
    respx.get(RSS_URL).mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 10, cache)
    assert excinfo.value.code == errors.RSS_UNAVAILABLE


@pytest.mark.anyio
@respx.mock
async def test_timeout_raises(cache) -> None:
    respx.get(RSS_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 10, cache)
    assert excinfo.value.code == errors.RSS_UNAVAILABLE


@pytest.mark.anyio
async def test_bad_username_is_rejected(cache) -> None:
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("../etc/passwd", 10, cache)
    assert excinfo.value.code == errors.INVALID_ARGUMENT


@pytest.mark.anyio
async def test_bad_limit_is_rejected(cache) -> None:
    with pytest.raises(ToolError) as excinfo:
        await recent_activity("example_user", 0, cache)
    assert excinfo.value.code == errors.INVALID_ARGUMENT


def test_half_star_fallback_rating() -> None:
    from letterboxd_mcp.rss import _parse_entry

    entry = _parse_entry({"title": "Bad Movie, 2024 - ½", "summary": "Watched on 2024-01-01"})
    assert entry["title"] == "Bad Movie"
    assert entry["year"] == 2024
    assert entry["rating"] == 0.5
