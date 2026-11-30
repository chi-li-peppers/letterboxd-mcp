"""Film identity: normalisation and list matching without guessing."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any

MIN_YEAR = 1880
MAX_YEAR = 2100


def normalize_title(title: Any) -> str:
    if not title:
        return ""
    text = unicodedata.normalize("NFKD", str(title))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def normalize_year(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        year = int(str(value).strip()[:4])
    except ValueError:
        return None
    return year if MIN_YEAR <= year <= MAX_YEAR else None


def title_key(row: dict[str, Any]) -> tuple[str, int | None]:
    return (normalize_title(row.get("title") or row.get("name")), normalize_year(row.get("year")))


def film_key(row: dict[str, Any]) -> tuple[str, ...]:
    """Stable identity: TMDB id first, then normalised title + year."""
    tmdb_id = row.get("tmdb_id")
    if tmdb_id not in (None, "", 0, "0"):
        return ("tmdb", str(tmdb_id))
    title, year = title_key(row)
    return ("title", title, str(year) if year else "")


def compare_lists(first: list[dict[str, Any]], second: list[dict[str, Any]]) -> dict[str, Any]:
    """Intersect two film lists by identity. Duplicate keys are reported, never guessed away."""

    def index(rows: list[dict[str, Any]]) -> dict[tuple[str, ...], list[dict[str, Any]]]:
        grouped: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[film_key(row)].append(row)
        return grouped

    left, right = index(first), index(second)
    all_keys = sorted(left.keys() | right.keys())
    ambiguous_keys = [
        key for key in all_keys if len(left.get(key, ())) > 1 or len(right.get(key, ())) > 1
    ]
    ambiguous_set = set(ambiguous_keys)

    shared = [left[key][0] for key in sorted(left.keys() & right.keys()) if key not in ambiguous_set]
    only_first = [rows[0] for key, rows in left.items() if key not in right and key not in ambiguous_set]
    only_second = [rows[0] for key, rows in right.items() if key not in left and key not in ambiguous_set]
    return {
        "shared": shared,
        "only_first": only_first,
        "only_second": only_second,
        "counts": {
            "shared": len(shared),
            "only_first": len(only_first),
            "only_second": len(only_second),
            "first_total": len(first),
            "second_total": len(second),
            "ambiguous": len(ambiguous_keys),
        },
        # Duplicate title+year on either side is never resolved by picking a row.
        "ambiguous": [
            {"first": left.get(key, []), "second": right.get(key, [])} for key in ambiguous_keys
        ],
    }


def best_candidate(
    query_title: Any, query_year: Any, candidates: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Pick the single TMDB candidate for a Letterboxd row; None when missing or ambiguous."""
    want_title = normalize_title(query_title)
    want_year = normalize_year(query_year)
    if not want_title:
        return None
    same_title = [c for c in candidates if normalize_title(c.get("title")) == want_title]
    if want_year is not None:
        same_year = [c for c in same_title if candidate_year(c) == want_year]
        return same_year[0] if len(same_year) == 1 else None
    # 0 candidates: not found. More than one: ambiguous, the caller must not guess.
    return same_title[0] if len(same_title) == 1 else None


def candidate_year(candidate: dict[str, Any]) -> int | None:
    if candidate.get("year"):
        return normalize_year(candidate["year"])
    release = str(candidate.get("release_date") or "")
    return normalize_year(release[:4]) if release else None
