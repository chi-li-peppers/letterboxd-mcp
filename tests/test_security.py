from __future__ import annotations

import csv
from pathlib import Path

import pytest

from letterboxd_mcp import errors
from letterboxd_mcp.config import Settings
from letterboxd_mcp.tools.export import export_recommendations_csv

MOVIES = [{"Title": "Heat", "Year": 1995, "tmdbID": 949}]


@pytest.mark.anyio
async def test_path_traversal_is_denied(settings: Settings) -> None:
    response = await export_recommendations_csv(
        settings, movies=MOVIES, output_path="../../evil.csv"
    )
    assert response["success"] is False
    assert response["error"]["code"] == errors.FILE_ACCESS_DENIED


@pytest.mark.anyio
async def test_absolute_path_outside_export_dir_is_denied(settings: Settings) -> None:
    response = await export_recommendations_csv(
        settings, movies=MOVIES, output_path="/tmp/letterboxd-evil.csv"
    )
    assert response["error"]["code"] == errors.FILE_ACCESS_DENIED


@pytest.mark.anyio
async def test_symlink_escape_is_denied(settings: Settings, tmp_path: Path) -> None:
    outside = tmp_path / "outside.csv"
    outside.write_text("keep me", encoding="utf-8")
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    (settings.export_dir / "link.csv").symlink_to(outside)

    response = await export_recommendations_csv(settings, movies=MOVIES, output_path="link.csv")
    assert response["error"]["code"] == errors.FILE_ACCESS_DENIED
    assert outside.read_text(encoding="utf-8") == "keep me"


@pytest.mark.anyio
async def test_symlinked_parent_directory_is_denied(settings: Settings, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    (settings.export_dir / "sub").symlink_to(outside, target_is_directory=True)

    response = await export_recommendations_csv(
        settings, movies=MOVIES, output_path="sub/films.csv"
    )
    assert response["error"]["code"] == errors.FILE_ACCESS_DENIED


@pytest.mark.anyio
async def test_csv_formula_injection_is_neutralised(settings: Settings) -> None:
    movies = [
        {"Title": "=cmd|' /C calc'!A1", "Year": 2020, "tmdbID": 1},
        {"Title": "Heat", "Year": 1995, "tmdbID": 949},
    ]
    response = await export_recommendations_csv(settings, movies=movies, output_path="pick.csv")
    assert response["success"] is True

    with open(response["data"]["path"], newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["Title"] == "'=cmd|' /C calc'!A1"
    assert rows[1]["Title"] == "Heat"


@pytest.mark.anyio
async def test_existing_file_is_not_overwritten(settings: Settings) -> None:
    first = await export_recommendations_csv(settings, movies=MOVIES, output_path="pick.csv")
    assert first["success"] is True

    second = await export_recommendations_csv(settings, movies=MOVIES, output_path="pick.csv")
    assert second["error"]["code"] == errors.FILE_ALREADY_EXISTS

    third = await export_recommendations_csv(
        settings, movies=MOVIES, output_path="pick.csv", overwrite=True
    )
    assert third["success"] is True


@pytest.mark.anyio
async def test_writes_into_a_subdirectory_of_the_export_dir(settings: Settings) -> None:
    response = await export_recommendations_csv(settings, movies=MOVIES, output_path="sub/pick.csv")
    assert response["success"] is True
    path = Path(response["data"]["path"])
    assert path.exists()
    assert settings.export_dir in path.parents


@pytest.mark.anyio
async def test_invalid_movie_is_rejected(settings: Settings) -> None:
    response = await export_recommendations_csv(
        settings, movies=[{"Title": "Heat", "Year": 1995}], output_path="pick.csv"
    )
    assert response["error"]["code"] == errors.INVALID_ARGUMENT


@pytest.mark.anyio
async def test_invalid_archive_entries_are_rejected(zip_factory, tmp_path: Path) -> None:
    from letterboxd_mcp.csv_parser import load_export
    from letterboxd_mcp.errors import ToolError

    path = zip_factory({"watchlist.csv/../../escape.csv": b"Date,Name,Year\n"})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_symlinked_csv_in_export_folder_is_ignored(tmp_path: Path) -> None:
    from letterboxd_mcp.csv_parser import load_export

    secret = tmp_path / "secret.csv"
    secret.write_text("Date,Name,Year\n2024-01-01,Private Film,2020\n", encoding="utf-8")
    export_dir = tmp_path / "export"
    export_dir.mkdir()
    (export_dir / "watched.csv").write_text(
        "Date,Name,Year\n2024-01-01,Heat,1995\n", encoding="utf-8"
    )
    (export_dir / "watchlist.csv").symlink_to(secret)

    export = load_export(export_dir)
    assert "watchlist" not in export.rows
    assert [row["name"] for row in export.file("watched")] == ["Heat"]


@pytest.mark.anyio
async def test_non_positive_tmdb_id_is_rejected(settings: Settings) -> None:
    for bad_id in (0, -5, "0"):
        response = await export_recommendations_csv(
            settings,
            movies=[{"Title": "Heat", "Year": 1995, "tmdbID": bad_id}],
            output_path="pick.csv",
        )
        assert response["success"] is False
        assert response["error"]["code"] == errors.INVALID_ARGUMENT


@pytest.mark.anyio
async def test_movie_row_accepts_lowercase_aliases(settings: Settings) -> None:
    from letterboxd_mcp.models import MovieRow

    row = MovieRow.model_validate({"title": "Heat", "year": 1995, "tmdb_id": 949})
    response = await export_recommendations_csv(
        settings, movies=[row.model_dump()], output_path="lower.csv"
    )
    assert response["success"] is True


@pytest.mark.anyio
async def test_null_byte_in_output_path_is_rejected(settings: Settings) -> None:
    response = await export_recommendations_csv(
        settings, movies=MOVIES, output_path="pick\x00.csv"
    )
    assert response["success"] is False
    assert response["error"]["code"] == errors.INVALID_ARGUMENT
