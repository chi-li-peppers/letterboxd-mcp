"""Factual statistics from the local export. No interpretation, no invented metadata."""

from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean, median
from typing import Any

from .csv_parser import Export
from .matching import film_key, normalize_year

TOP_N = 10


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _month(value: str | None) -> str | None:
    value = (value or "").strip()
    return value[:7] if len(value) >= 7 and value[4] == "-" else None


def _year_of(value: str | None) -> int | None:
    month = _month(value)
    return int(month[:4]) if month else None


def _unavailable(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": reason}


def analyze(export: Export) -> dict[str, Any]:
    watched = export.file("watched")
    ratings = export.file("ratings")
    diary = export.file("diary")
    all_rows = watched + ratings + diary

    unique_films = {film_key(row) for row in all_rows}
    # Year/decade stats count each film once: the same film in watched, ratings and diary is one film.
    unique_rows = {}
    for row in all_rows:
        unique_rows.setdefault(film_key(row), row)
    rating_values = [v for v in (_to_float(row.get("rating")) for row in ratings) if v is not None]
    distribution = Counter(f"{value:g}" for value in rating_values)

    release_years = [
        y for y in (normalize_year(row.get("year")) for row in unique_rows.values()) if y
    ]
    decade_counter = Counter(f"{year // 10 * 10}s" for year in release_years)

    months = Counter(
        m for m in (_month(row.get("watched date") or row.get("date", "")) for row in diary) if m
    )
    rewatches = sum(
        1 for row in diary if (row.get("rewatch") or "").strip().lower() in ("yes", "true", "1")
    )
    tags = Counter(
        tag.strip()
        for row in diary
        for tag in (row.get("tags") or "").split(",")
        if tag.strip()
    )

    ratings_by_year: dict[int, list[float]] = defaultdict(list)
    for row in ratings:
        value = _to_float(row.get("rating"))
        year = _year_of(row.get("date"))
        if value is not None and year:
            ratings_by_year[year].append(value)

    notes: list[str] = []
    if not ratings:
        notes.append("ratings.csv is empty or missing: rating statistics are not available")
    if not diary:
        notes.append("diary.csv is empty or missing: activity over time is not available")

    return {
        "films": {
            "watched_rows": len(watched),
            "unique_films": len(unique_films),
            "diary_entries": len(diary),
            "unique_diary_films": len({film_key(row) for row in diary}),
            "ratings_count": len(rating_values),
            "rewatches": rewatches,
        },
        "ratings": {
            "average": round(mean(rating_values), 2) if rating_values else None,
            "median": round(median(rating_values), 2) if rating_values else None,
            "distribution": dict(sorted(distribution.items(), key=lambda kv: float(kv[0]))),
        },
        "years": {
            "top_release_years": [
                {"year": year, "count": count}
                for year, count in Counter(release_years).most_common(TOP_N)
            ],
            "top_decades": [
                {"decade": decade, "count": count} for decade, count in decade_counter.most_common(5)
            ],
        },
        "activity": {
            "by_month": [
                {"month": month, "count": count} for month, count in sorted(months.items())[-12:]
            ],
            "average_rating_by_year": [
                {"year": year, "average": round(mean(values), 2), "count": len(values)}
                for year, values in sorted(ratings_by_year.items())
                if len(values) >= 2
            ],
        },
        "tags": [{"tag": tag, "count": count} for tag, count in tags.most_common(TOP_N)],
        # Letterboxd exports carry no genres or crew, so these stay empty until the agent
        # enriches films through TMDB (filter_watchlist does that for watchlists only).
        "metadata": {
            "genres": _unavailable("No genre data in the Letterboxd export"),
            "directors": _unavailable("No crew data in the Letterboxd export"),
            "actors": _unavailable("No cast data in the Letterboxd export"),
        },
        "notes": notes,
    }
