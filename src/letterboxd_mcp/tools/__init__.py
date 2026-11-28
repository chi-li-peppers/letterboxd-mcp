"""Thin tool layer: argument handling, envelope, logging. Business logic lives in core modules."""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .. import errors
from ..cache import Cache
from ..config import Settings
from ..csv_parser import Export, load_export
from ..csv_parser import fingerprint as export_fingerprint
from ..errors import ToolError
from ..models import fail, ok

log = logging.getLogger("letterboxd_mcp.tools")

EXPORT_TTL = 24 * 3600
Handler = Callable[..., Awaitable[Any]]


def tool(name: str, source: str = "local_export") -> Callable[[Handler], Handler]:
    """Wrap a core call: uniform envelope, stable error codes, one log line per call."""

    def decorate(fn: Handler) -> Handler:
        @functools.wraps(fn)
        async def inner(*args: Any, **kwargs: Any) -> dict[str, Any]:
            started = time.monotonic()
            try:
                result = await fn(*args, **kwargs)
                data, metadata = result if isinstance(result, tuple) else (result, {})
                envelope = ok(data, {"source": source, **metadata})
            except ToolError as exc:
                envelope = fail(exc.code, exc.message, {"source": source})
            except Exception:  # noqa: BLE001 - tool boundary must never leak a traceback
                log.exception("tool %s failed", name)
                envelope = fail(errors.INTERNAL_ERROR, "Unexpected internal error", {"source": source})
            log.info(
                "tool=%s ok=%s ms=%d",
                name,
                envelope["success"],
                int((time.monotonic() - started) * 1000),
            )
            return envelope

        return inner

    return decorate


def read_export(settings: Settings, cache: Cache, profile: str | None = None) -> tuple[Export, bool]:
    """Load an export, reusing the cached parse until the export changes on disk."""
    path = settings.export_for(profile)
    key = f"export:{path}:{export_fingerprint(path)}"
    cached = cache.get(key)
    if cached:
        return (
            Export(
                rows=cached["rows"],
                source=path,
                files=cached["files"],
                modified=cached["modified"],
                fingerprint=key,
            ),
            True,
        )
    export = load_export(path)
    cache.invalidate_prefix(f"export:{path}:")
    cache.set(key, {"rows": export.rows, "files": export.files, "modified": export.modified}, EXPORT_TTL)
    return export, False
