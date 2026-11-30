"""MCP server assembly: six thin tools over the core modules, stdio transport."""

from __future__ import annotations

import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__, errors
from .cache import Cache
from .config import Settings
from .models import MovieRow, fail
from .tmdb import TMDB
from .tools.activity import get_recent_activity as _recent_activity
from .tools.export import export_recommendations_csv as _export_csv
from .tools.taste import analyze_taste as _analyze_taste
from .tools.watchlist import compare_watchlists as _compare_watchlists
from .tools.watchlist import filter_watchlist as _filter_watchlist
from .tools.watchlist import get_watchlist as _get_watchlist

INSTRUCTIONS = (
    "Read-only access to a user's local Letterboxd export plus their public RSS feed. "
    "Facts only: statistics and structured lists. Interpret taste and recommend films "
    "yourself from the data these tools return."
)


def build_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or Settings.from_env()
    cache = Cache(settings.cache_dir)
    tmdb = TMDB(settings.tmdb_api_key, cache)
    server = MCPServer("letterboxd-mcp", version=__version__, instructions=INSTRUCTIONS)

    @server.tool()
    async def get_recent_activity(username: str | None = None, limit: int = 20) -> dict[str, Any]:
        """Recent Letterboxd activity (watches, reviews) from the public RSS feed."""
        return await _recent_activity(settings, cache, username=username, limit=limit)

    @server.tool()
    async def get_watchlist(username: str | None = None, use_local_export: bool = True) -> dict[str, Any]:
        """Watchlist from a local export profile. A snapshot, not live Letterboxd data.

        `username` selects a configured profile name (default: the "default" profile).
        Only local exports are supported: there is no live Letterboxd access.
        """
        if not use_local_export:
            return fail(
                errors.INVALID_ARGUMENT,
                "Only local exports are supported: set LETTERBOXD_EXPORT_PATH to a ZIP or CSV folder",
                {"source": "local_export"},
            )
        return await _get_watchlist(settings, cache, tmdb, username=username)

    @server.tool()
    async def filter_watchlist(
        username: str | None = None,
        max_runtime: int | None = None,
        min_year: int | None = None,
        max_year: int | None = None,
        genres: list[str] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Filter the local watchlist by runtime, release year and genre (runtime/genre need TMDB)."""
        return await _filter_watchlist(
            settings,
            cache,
            tmdb,
            username=username,
            max_runtime=max_runtime,
            min_year=min_year,
            max_year=max_year,
            genres=genres,
            limit=limit,
        )

    @server.tool()
    async def analyze_taste(username: str | None = None) -> dict[str, Any]:
        """Factual statistics from diary/ratings/watched: counts, averages, years, tags."""
        return await _analyze_taste(settings, cache, username=username)

    @server.tool()
    async def compare_watchlists(user1: str, user2: str) -> dict[str, Any]:
        """Compare two locally configured watchlist profiles. Never reads another account."""
        return await _compare_watchlists(settings, cache, tmdb, user1=user1, user2=user2)

    @server.tool()
    async def export_recommendations_csv(
        movies: list[MovieRow], output_path: str, overwrite: bool = False
    ) -> dict[str, Any]:
        """Write a Letterboxd-compatible CSV (Title,Year,tmdbID) inside LETTERBOXD_EXPORT_DIR."""
        return await _export_csv(
            settings,
            movies=[movie.model_dump() for movie in movies],
            output_path=output_path,
            overwrite=overwrite,
        )

    return server


def main() -> None:
    # stdout belongs to the MCP transport: every log line goes to stderr.
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # httpx logs full request URLs at INFO: that would put TMDB api_key and usernames into stderr.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    build_server().run()


if __name__ == "__main__":
    main()
