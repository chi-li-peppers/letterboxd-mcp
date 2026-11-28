"""get_recent_activity: public RSS only."""

from __future__ import annotations

from typing import Any

from .. import errors
from ..cache import Cache
from ..config import Settings
from ..errors import ToolError
from ..rss import MAX_LIMIT, recent_activity
from . import tool


@tool("get_recent_activity", source="letterboxd_rss")
async def get_recent_activity(
    settings: Settings, cache: Cache, *, username: str | None = None, limit: int = 20
) -> tuple[dict[str, Any], dict[str, Any]]:
    name = (username or settings.username or "").strip()
    if not name:
        raise ToolError(
            errors.INVALID_ARGUMENT,
            "username is required (argument or LETTERBOXD_USERNAME)",
        )
    if limit < 1 or limit > MAX_LIMIT:
        raise ToolError(errors.INVALID_ARGUMENT, f"limit must be between 1 and {MAX_LIMIT}")

    activities, cached = await recent_activity(name, limit, cache)
    return (
        {"username": name, "count": len(activities), "activities": activities},
        {"cached": cached},
    )
