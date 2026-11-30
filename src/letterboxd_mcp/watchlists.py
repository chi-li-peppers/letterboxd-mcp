"""Watchlist: local rows, optional TMDB filtering, two-profile comparison."""

from __future__ import annotations

from typing import Any

from . import errors
from .csv_parser import Export
from .errors import ToolError
from .matching import compare_lists, normalize_title, normalize_year
from .tmdb import TMDB

# One TMDB search+details pair per film; this cap keeps a single call from burning the quota.
ENRICH_CAP = 60


def watchlist_rows(export: Export) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for position, row in enumerate(export.file("watchlist"), start=1):
        rows.append(
            {
                "title": row.get("name") or None,
                "year": normalize_year(row.get("year")),
                "letterboxd_uri": row.get("letterboxd uri") or None,
                "tmdb_id": int(row["tmdb id"]) if (row.get("tmdb id") or "").isdigit() else None,
                "position": position,
            }
        )
    return rows


async def filter_watchlist(
    export: Export,
    tmdb: TMDB,
    *,
    max_runtime: int | None = None,
    min_year: int | None = None,
    max_year: int | None = None,
    genres: list[str] | None = None,
    limit: int = 50,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if limit < 1:
        raise ToolError(errors.INVALID_ARGUMENT, "limit must be a positive integer")
    if max_runtime is not None and max_runtime < 1:
        raise ToolError(errors.INVALID_ARGUMENT, "max_runtime must be a positive number of minutes")
    for name, value in (("min_year", min_year), ("max_year", max_year)):
        if value is not None and not 1880 <= value <= 2100:
            raise ToolError(errors.INVALID_ARGUMENT, f"{name} must be a four-digit year")
    if min_year and max_year and min_year > max_year:
        raise ToolError(errors.INVALID_ARGUMENT, "min_year must not be greater than max_year")

    wanted_genres = [genre.strip().lower() for genre in (genres or []) if genre.strip()]
    rows = [row for row in watchlist_rows(export) if row["title"]]
    notes: list[str] = []

    checked = [
        row
        for row in rows
        if (min_year is None or (row["year"] or 0) >= min_year)
        and (max_year is None or (row["year"] or 9999) <= max_year)
    ]

    needs_metadata = max_runtime is not None or bool(wanted_genres)
    if needs_metadata and not tmdb.enabled:
        raise ToolError(
            errors.TMDB_UNAVAILABLE,
            "Filtering by runtime or genre needs TMDB_API_KEY; only year filtering works offline",
        )

    unenriched = 0
    cached = False
    partial = False
    if needs_metadata:
        candidates = checked[:ENRICH_CAP]
        if len(checked) > len(candidates):
            notes.append(
                f"Only the first {ENRICH_CAP} of {len(checked)} films were enriched via TMDB"
            )
            partial = True
        records, failures, cached = await tmdb.enrich_many(
            [(row["title"], row["year"]) for row in candidates]
        )
        if failures:
            notes.append(f"{len(failures)} TMDB lookups failed")
            partial = True
        for row in candidates:
            key = f"{normalize_title(row['title'])}:{row['year'] or ''}"
            record = records.get(key)
            if record:
                row["tmdb_id"] = record["tmdb_id"]
                row["runtime"] = record["runtime"]
                row["genres"] = record["genres"]
            else:
                row["runtime"] = None
                row["genres"] = None

    matched: list[dict[str, Any]] = []
    for row in checked:
        if not needs_metadata:
            matched.append(row)
            continue
        runtime, row_genres = row.get("runtime"), row.get("genres")
        if (max_runtime is not None and runtime is None) or (wanted_genres and row_genres is None):
            unenriched += 1
            continue
        if max_runtime is not None and runtime > max_runtime:
            continue
        if wanted_genres and not {g.lower() for g in row_genres} & set(wanted_genres):
            continue
        matched.append(row)

    if unenriched:
        notes.append(f"{unenriched} films could not be matched in TMDB and were left out")
        partial = True

    data = {
        "movies": matched[:limit],
        "checked": len(checked),
        "matched": len(matched),
        "unenriched": unenriched,
        "watchlist_total": len(rows),
        "metadata_required": needs_metadata,
    }
    metadata = {"partial": partial, "cached": cached, "notes": notes}
    return data, metadata


def compare_watchlists(
    export_first: Export, export_second: Export
) -> dict[str, Any]:
    first = [row for row in watchlist_rows(export_first) if row["title"]]
    second = [row for row in watchlist_rows(export_second) if row["title"]]
    result = compare_lists(first, second)
    return {
        **result,
        "sources": {
            "first": {"file": export_first.source.name, "modified": export_first.modified},
            "second": {"file": export_second.source.name, "modified": export_second.modified},
        },
    }
