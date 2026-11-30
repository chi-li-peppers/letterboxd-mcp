from __future__ import annotations

from pathlib import Path

from letterboxd_mcp.analytics import analyze
from letterboxd_mcp.csv_parser import load_export


def test_counts_entries_and_unique_films_separately(fixtures: Path) -> None:
    stats = analyze(load_export(fixtures))
    films = stats["films"]
    assert films["watched_rows"] == 4
    assert films["unique_films"] == 3
    assert films["diary_entries"] == 3
    assert films["unique_diary_films"] == 3
    assert films["rewatches"] == 1
    assert films["ratings_count"] == 3


def test_rating_statistics(fixtures: Path) -> None:
    ratings = analyze(load_export(fixtures))["ratings"]
    assert ratings["average"] == 4.5
    assert ratings["median"] == 4.5
    assert ratings["distribution"] == {"4": 1, "4.5": 1, "5": 1}


def test_years_and_tags(fixtures: Path) -> None:
    stats = analyze(load_export(fixtures))
    # Each film counts once for release-year stats, even when it is in watched, ratings and diary.
    years = {entry["year"]: entry["count"] for entry in stats["years"]["top_release_years"]}
    assert years == {2000: 1, 1995: 1, 1979: 1}
    decades = {entry["decade"]: entry["count"] for entry in stats["years"]["top_decades"]}
    assert decades == {"2000s": 1, "1990s": 1, "1970s": 1}
    assert stats["tags"][0] == {"tag": "slow", "count": 2}


def test_genres_are_not_invented(fixtures: Path) -> None:
    metadata = analyze(load_export(fixtures))["metadata"]
    assert metadata["genres"]["available"] is False
    assert metadata["directors"]["available"] is False


def test_activity_by_month(fixtures: Path) -> None:
    activity = analyze(load_export(fixtures))["activity"]
    assert activity["by_month"] == [
        {"month": "2024-01", "count": 2},
        {"month": "2024-03", "count": 1},
    ]


def test_empty_export_returns_zeros(tmp_path: Path) -> None:
    (tmp_path / "watched.csv").write_text("Date,Name,Year\n", encoding="utf-8")
    stats = analyze(load_export(tmp_path))
    assert stats["films"]["unique_films"] == 0
    assert stats["ratings"]["average"] is None
    assert stats["notes"]


def test_missing_ratings_is_reported(tmp_path: Path) -> None:
    (tmp_path / "watched.csv").write_text(
        "Date,Name,Year\n2024-01-01,Heat,1995\n", encoding="utf-8"
    )
    stats = analyze(load_export(tmp_path))
    assert stats["films"]["unique_films"] == 1
    assert any("ratings.csv" in note for note in stats["notes"])


def test_diary_prefers_watched_date_over_log_date(tmp_path: Path) -> None:
    (tmp_path / "diary.csv").write_text(
        "Date,Name,Year,Watched Date\n2024-05-01,Heat,1995,2024-02-14\n", encoding="utf-8"
    )
    stats = analyze(load_export(tmp_path))
    assert stats["activity"]["by_month"] == [{"month": "2024-02", "count": 1}]
