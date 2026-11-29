from __future__ import annotations

from pathlib import Path

import pytest

from letterboxd_mcp import errors
from letterboxd_mcp.csv_parser import load_export
from letterboxd_mcp.errors import ToolError


def test_reads_folder_of_csvs(fixtures: Path) -> None:
    export = load_export(fixtures)
    assert export.files == ["diary.csv", "ratings.csv", "watched.csv", "watchlist.csv"]
    assert export.file("watched")[0]["name"] == "In the Mood for Love"
    assert export.file("diary")[0]["tags"] == "romance, slow"
    assert export.modified is not None
    assert export.fingerprint


def test_reads_single_csv(fixtures: Path) -> None:
    export = load_export(fixtures / "ratings.csv")
    assert set(export.rows) == {"ratings"}
    assert len(export.file("ratings")) == 3


def test_reads_zip_with_nested_folder(fixtures: Path, zip_factory) -> None:
    path = zip_factory(
        {
            f"letterboxd-example-2024-01-01/{name}": (fixtures / name).read_bytes()
            for name in ("diary.csv", "watchlist.csv")
        }
    )
    export = load_export(path)
    assert set(export.rows) == {"diary", "watchlist"}


def test_zip_with_path_traversal_is_rejected(zip_factory) -> None:
    path = zip_factory({"../evil.csv": b"Date,Name,Year\n"})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_zip_with_absolute_path_is_rejected(zip_factory) -> None:
    path = zip_factory({"/etc/passwd.csv": b"Date,Name,Year\n"})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_corrupted_zip_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.zip"
    path.write_bytes(b"PK\x03\x04 truncated")
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_oversized_archive_is_rejected(monkeypatch, zip_factory, fixtures: Path) -> None:
    monkeypatch.setattr("letterboxd_mcp.csv_parser.MAX_ARCHIVE_BYTES", 10)
    path = zip_factory({"watched.csv": (fixtures / "watched.csv").read_bytes()})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_archive_without_known_files_is_rejected(zip_factory) -> None:
    path = zip_factory({"notes.txt": b"nothing useful"})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_missing_name_column_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "watched.csv"
    path.write_text("Date,Year\n2024-01-01,2000\n", encoding="utf-8")
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_empty_csv_is_not_an_error(tmp_path: Path) -> None:
    path = tmp_path / "diary.csv"
    path.write_text("Date,Name,Year\n", encoding="utf-8")
    export = load_export(path)
    assert export.file("diary") == []


def test_folder_without_exports_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "readme.txt").write_text("hi", encoding="utf-8")
    with pytest.raises(ToolError) as excinfo:
        load_export(tmp_path)
    assert excinfo.value.code == errors.INVALID_EXPORT


def test_zip_with_duplicate_known_files_is_rejected(zip_factory, fixtures: Path) -> None:
    data = (fixtures / "diary.csv").read_bytes()
    path = zip_factory({"a/diary.csv": data, "b/diary.csv": data})
    with pytest.raises(ToolError) as excinfo:
        load_export(path)
    assert excinfo.value.code == errors.INVALID_EXPORT
