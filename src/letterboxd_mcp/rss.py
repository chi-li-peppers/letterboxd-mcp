"""Recent activity from the public Letterboxd RSS feed. No auth, no scraping, no workarounds."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import quote

import feedparser
import httpx

from . import errors
from .cache import Cache
from .errors import ToolError

log = logging.getLogger(__name__)

CACHE_TTL = 24 * 3600
MAX_BYTES = 2 * 1024 * 1024
MAX_LIMIT = 100
USER_AGENT = "letterboxd-mcp/0.1 (+rss reader)"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _field(entry: Any, *names: str) -> Any:
    for name in names:
        value = entry.get(name)
        if value not in (None, ""):
            return value
    return None


def _rating(value: Any) -> float | None:
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _stars(text: str | None) -> float | None:
    """'★★★½' -> 3.5, '½' -> 0.5, used only when the feed has no explicit rating element."""
    if not text:
        return None
    total = float(text.count("★")) + (0.5 if "½" in text else 0.0)
    return total if total > 0 else None


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("yes", "true", "1")


def _parse_entry(entry: Any) -> dict[str, Any]:
    raw_title = entry.get("title") or ""
    title = _field(entry, "letterboxd_filmtitle", "letterboxd:filmTitle")
    year = _field(entry, "letterboxd_filmyear", "letterboxd:filmYear")
    if not title:
        # Fallback: "Film Title, 1975 - ★★★★"
        head = raw_title.rsplit(" - ", 1)[0]
        title, _, maybe_year = head.rpartition(", ")
        if maybe_year.strip().isdigit():
            year = year or maybe_year.strip()
        else:
            title = head
    rating = _rating(_field(entry, "letterboxd_memberrating", "letterboxd:memberRating"))
    if rating is None:
        tail = raw_title.rsplit(" - ", 1)[-1]
        rating = _stars(tail if ("★" in tail or "½" in tail) else None)
    watched = _field(entry, "letterboxd_watcheddate", "letterboxd:watchedDate")
    published = entry.get("published") or entry.get("updated")
    summary = re.sub(r"<[^>]+>", "", entry.get("summary") or "").strip()
    # Letterboxd puts a review in the body; a plain watch only says "Watched on <date>".
    is_review = bool(summary) and not summary.lower().startswith("watched on")
    return {
        "title": (title or raw_title).strip(),
        "year": int(year) if str(year or "").isdigit() else None,
        "type": "review" if is_review else "watch",
        "rating": rating,
        "rewatch": _truthy(_field(entry, "letterboxd_rewatch", "letterboxd:rewatch")),
        "date": watched or published,
        "link": entry.get("link"),
    }


async def recent_activity(
    username: str, limit: int, cache: Cache
) -> tuple[list[dict[str, Any]], bool]:
    """Return (activities, from_cache). Raises ToolError when the feed cannot be used."""
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise ToolError(errors.INVALID_ARGUMENT, "username must be a plain Letterboxd username")
    if not 1 <= limit <= MAX_LIMIT:
        raise ToolError(errors.INVALID_ARGUMENT, f"limit must be between 1 and {MAX_LIMIT}")

    key = f"rss:{username.lower()}"
    cached = await asyncio.to_thread(cache.get, key)
    if cached is not None:  # [] is a real cached answer, not a miss
        return cached[:limit], True

    url = f"https://letterboxd.com/{quote(username)}/rss/"
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            async with client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as response:
                if response.status_code == 404:
                    raise ToolError(
                        errors.RSS_UNAVAILABLE,
                        "No public Letterboxd RSS for this username (profile missing or RSS disabled)",
                    )
                if response.status_code != 200:
                    raise ToolError(
                        errors.RSS_UNAVAILABLE,
                        f"Letterboxd RSS returned HTTP {response.status_code}",
                    )
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > MAX_BYTES:
                        raise ToolError(
                            errors.RSS_UNAVAILABLE, "Letterboxd RSS response is unexpectedly large"
                        )
                body = bytes(chunks)
    except httpx.HTTPError as exc:
        log.info("rss request failed: %s", type(exc).__name__)
        raise ToolError(errors.RSS_UNAVAILABLE, "Could not reach Letterboxd RSS") from exc

    feed = await asyncio.to_thread(feedparser.parse, body)
    if feed.get("bozo") and not feed.get("entries"):
        raise ToolError(errors.RSS_UNAVAILABLE, "Letterboxd RSS response is not valid RSS")

    activities = [_parse_entry(entry) for entry in feed.get("entries", [])]
    await asyncio.to_thread(cache.set, key, activities, CACHE_TTL)
    log.info("rss fetched: entries=%d", len(activities))
    return activities[:limit], False
