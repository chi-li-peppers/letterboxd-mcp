"""Optional TMDB enrichment: cached, concurrency-limited, bounded retries."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from . import errors
from .cache import Cache
from .errors import ToolError
from .matching import best_candidate, normalize_title, normalize_year

log = logging.getLogger(__name__)

API_ROOT = "https://api.themoviedb.org/3"
CACHE_TTL = 30 * 24 * 3600
MAX_RETRIES = 2
MAX_RETRY_AFTER = 10.0
USER_AGENT = "letterboxd-mcp/0.1"


def _retry_after(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After")
    try:
        return min(max(float(raw), 0.0), MAX_RETRY_AFTER) if raw else 1.0
    except ValueError:
        return 1.0


class TMDB:
    def __init__(
        self,
        api_key: str | None,
        cache: Cache,
        *,
        concurrency: int = 4,
        timeout: float = 10.0,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.cache = cache
        self.timeout = timeout
        self.enabled = bool(self.api_key)
        self._sem = asyncio.Semaphore(concurrency)

    def _auth(self) -> tuple[dict[str, str], dict[str, str]]:
        # v4 keys are JWTs (Bearer); v3 keys are 32-char hex (query parameter).
        if self.api_key.startswith("eyJ"):
            return {"Authorization": f"Bearer {self.api_key}"}, {}
        return {}, {"api_key": self.api_key}

    async def _get(self, client: httpx.AsyncClient, path: str, params: dict[str, Any]) -> dict[str, Any]:
        headers, extra = self._auth()
        url = f"{API_ROOT}{path}"
        for attempt in range(MAX_RETRIES + 1):
            response = await client.get(url, params={**params, **extra}, headers=headers)
            if response.status_code == 429:
                if attempt == MAX_RETRIES:
                    raise ToolError(errors.TMDB_RATE_LIMITED, "TMDB rate limit exceeded")
                await asyncio.sleep(_retry_after(response))
                continue
            if response.status_code == 401:
                raise ToolError(errors.TMDB_UNAVAILABLE, "TMDB rejected the API key")
            if response.status_code >= 500 and attempt < MAX_RETRIES:
                await asyncio.sleep(1.0)
                continue
            if response.status_code != 200:
                raise ToolError(
                    errors.TMDB_UNAVAILABLE, f"TMDB returned HTTP {response.status_code}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise ToolError(errors.TMDB_UNAVAILABLE, "TMDB returned malformed JSON") from exc
        raise ToolError(errors.TMDB_UNAVAILABLE, "TMDB request failed")

    async def _lookup(
        self, client: httpx.AsyncClient, title: str, year: int | None
    ) -> tuple[dict[str, Any] | None, bool]:
        key = f"tmdb:film:{normalize_title(title)}:{normalize_year(year) or ''}"
        cached = await asyncio.to_thread(self.cache.get, key)
        if cached is not None:
            return (cached if cached.get("found") else None), True

        params: dict[str, Any] = {"query": title, "include_adult": "false"}
        if year:
            params["year"] = year
        payload = await self._get(client, "/search/movie", params)
        candidates = [
            {
                "id": item.get("id"),
                "title": item.get("title"),
                "year": (item.get("release_date") or "")[:4],
                "release_date": item.get("release_date"),
            }
            for item in payload.get("results", [])
        ]
        match = best_candidate(title, year, candidates)
        if match is None:
            # Cache the miss too, otherwise every call burns the same search request.
            await asyncio.to_thread(self.cache.set, key, {"found": False}, CACHE_TTL)
            return None, False

        details: dict[str, Any] = {}
        details_ok = True
        try:
            details = await self._get(client, f"/movie/{match['id']}", {})
        except ToolError:
            # Details only add runtime/genres; a search hit is still useful.
            details_ok = False

        raw_runtime = details.get("runtime")
        runtime = raw_runtime if isinstance(raw_runtime, int) and raw_runtime > 0 else None
        record = {
            "found": True,
            "tmdb_id": match["id"],
            "title": details.get("title") or match.get("title"),
            "original_title": details.get("original_title"),
            "year": normalize_year((details.get("release_date") or match.get("release_date") or "")[:4]),
            "runtime": runtime,
            "genres": [genre.get("name") for genre in details.get("genres", []) if genre.get("name")],
        }
        # A failed details call must not pin a runtime-less record in the cache for 30 days.
        if details_ok:
            await asyncio.to_thread(self.cache.set, key, record, CACHE_TTL)
        return record, False

    async def enrich_many(
        self, items: list[tuple[str, int | None]]
    ) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]], bool]:
        """Return (records by normalised title+year, failures, any_cache_hit)."""
        if not self.enabled:
            raise ToolError(
                errors.TMDB_UNAVAILABLE,
                "TMDB_API_KEY is not set; runtime and genre filtering needs TMDB metadata",
            )
        records: dict[str, dict[str, Any]] = {}
        failures: list[dict[str, str]] = []
        used_cache = False

        # Duplicate films in an export must not cost duplicate API calls.
        unique: dict[str, tuple[str, int | None]] = {}
        for title, year in items:
            unique.setdefault(f"{normalize_title(title)}:{normalize_year(year) or ''}", (title, year))
        items = list(unique.values())

        async with httpx.AsyncClient(
            timeout=self.timeout, headers={"User-Agent": USER_AGENT}
        ) as client:

            async def one(title: str, year: int | None) -> None:
                nonlocal used_cache
                async with self._sem:
                    try:
                        record, cached = await self._lookup(client, title, year)
                    except (TimeoutError, ToolError, httpx.HTTPError) as exc:
                        code = exc.code if isinstance(exc, ToolError) else errors.TMDB_UNAVAILABLE
                        failures.append({"title": title, "code": code})
                        log.info("tmdb lookup failed: %s", code)
                        return
                used_cache = used_cache or cached
                if record:
                    records[f"{normalize_title(title)}:{normalize_year(year) or ''}"] = record

            await asyncio.gather(*(one(title, year) for title, year in items))

        if failures and not records and len(failures) == len(items):
            # Every lookup failed: that is a broken configuration (bad key, outage), not a partial result.
            raise ToolError(failures[0]["code"], "TMDB lookups failed for every film")

        log.info("tmdb enriched %d/%d films", len(records), len(items))
        return records, failures, used_cache
