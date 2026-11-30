"""export_recommendations_csv: validated, atomic, confined to LETTERBOXD_EXPORT_DIR."""

from __future__ import annotations

import asyncio
import csv
import os
import tempfile
from pathlib import Path
from typing import Any

from .. import errors
from ..config import Settings
from ..errors import ToolError
from . import tool

COLUMNS = ("Title", "Year", "tmdbID")
# Characters a spreadsheet treats as the start of a formula.
INJECTION_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value: Any) -> str:
    text = "" if value is None else str(value).strip()
    return "'" + text if text.startswith(INJECTION_PREFIXES) else text


def _validate(movies: Any) -> list[dict[str, str]]:
    if not isinstance(movies, list) or not movies:
        raise ToolError(errors.INVALID_ARGUMENT, "movies must be a non-empty list")
    rows: list[dict[str, str]] = []
    for index, movie in enumerate(movies):
        if not isinstance(movie, dict):
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] must be an object")
        title = str(movie.get("Title") or movie.get("title") or "").strip()
        if not title:
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has no Title")
        try:
            year = int(str(movie.get("Year") or movie.get("year"))[:4])
        except (TypeError, ValueError) as exc:
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has an invalid Year") from exc
        if not 1880 <= year <= 2100:
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has an invalid Year")
        raw_tmdb = movie.get("tmdbID") or movie.get("tmdb_id")
        if raw_tmdb in (None, ""):
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has no tmdbID")
        try:
            tmdb_id = int(str(raw_tmdb))
        except ValueError as exc:
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has an invalid tmdbID") from exc
        if tmdb_id < 1:
            raise ToolError(errors.INVALID_ARGUMENT, f"movies[{index}] has an invalid tmdbID")
        rows.append({"Title": sanitize_cell(title), "Year": str(year), "tmdbID": str(tmdb_id)})
    return rows


def _target(settings: Settings, output_path: str) -> Path:
    if not output_path or not str(output_path).strip():
        raise ToolError(errors.INVALID_ARGUMENT, "output_path is required")
    if "\x00" in str(output_path):
        raise ToolError(errors.INVALID_ARGUMENT, "output_path contains an invalid null byte")
    raw = Path(os.path.expanduser(str(output_path).strip()))
    if not raw.is_absolute():
        raw = settings.export_dir / raw
    if not raw.name or raw.name in (".", ".."):
        raise ToolError(errors.INVALID_ARGUMENT, "output_path must name a file")

    # Resolve first, create second: nothing outside LETTERBOXD_EXPORT_DIR may be touched.
    allowed = settings.export_dir.resolve()
    parent = raw.parent.resolve()
    if parent != allowed and allowed not in parent.parents:
        raise ToolError(
            errors.FILE_ACCESS_DENIED, "output_path must stay inside LETTERBOXD_EXPORT_DIR"
        )
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ToolError(errors.FILE_ACCESS_DENIED, "cannot create the output directory") from exc

    target = parent / raw.name
    if target.is_symlink():
        raise ToolError(errors.FILE_ACCESS_DENIED, "refusing to write through a symlink")
    return target


def _write_csv(
    settings: Settings, rows: list[dict[str, str]], output_path: str, overwrite: bool
) -> Path:
    target = _target(settings, output_path)
    if target.exists() and not overwrite:
        raise ToolError(
            errors.FILE_ALREADY_EXISTS,
            f"{target.name} already exists in the export directory; pass overwrite=true",
        )

    # Atomic: write to a sibling temp file, then publish it with link()/replace().
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".letterboxd-mcp-", suffix=".csv")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(COLUMNS))
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        if overwrite:
            os.replace(tmp, target)
        else:
            # link() fails atomically if the target appeared after the check above.
            os.link(tmp, target)
            Path(tmp).unlink(missing_ok=True)
    except FileExistsError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise ToolError(errors.FILE_ALREADY_EXISTS, f"{target.name} already exists") from exc
    except Exception as exc:
        Path(tmp).unlink(missing_ok=True)
        if isinstance(exc, OSError):
            raise ToolError(errors.FILE_ACCESS_DENIED, "could not write the CSV file") from exc
        raise
    return target


@tool("export_recommendations_csv", source="file")
async def export_recommendations_csv(
    settings: Settings,
    *,
    movies: Any,
    output_path: str,
    overwrite: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    rows = _validate(movies)
    target = await asyncio.to_thread(_write_csv, settings, rows, output_path, overwrite)

    return (
        {"path": str(target), "rows": len(rows), "columns": list(COLUMNS)},
        {"notes": ["Import this file in Letterboxd: Settings → Import & Export"]},
    )
