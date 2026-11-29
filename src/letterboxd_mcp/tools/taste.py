"""analyze_taste: facts from the local export, nothing inferred."""

from __future__ import annotations

import asyncio
from typing import Any

from ..analytics import analyze
from ..cache import Cache
from ..config import Settings
from . import read_export, tool


@tool("analyze_taste")
async def analyze_taste(
    settings: Settings, cache: Cache, *, username: str | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    profile = "default" if username in (None, "", "default") else username
    export, cached = await asyncio.to_thread(read_export, settings, cache, profile)
    stats = analyze(export)
    return (
        {"statistics": stats},
        {
            **export.meta(),
            "cached": cached,
            "partial": bool(stats["notes"]),
            "notes": stats["notes"],
        },
    )
