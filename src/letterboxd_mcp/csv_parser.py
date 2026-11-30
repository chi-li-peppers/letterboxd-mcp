"""Safe reading of a Letterboxd export: a ZIP, a folder of CSVs, or a single CSV."""

from __future__ import annotations

import csv
import io
import logging
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import errors
from .errors import ToolError

log = logging.getLogger(__name__)

# Files Letterboxd puts in the export we care about.
KNOWN_FILES = ("diary", "ratings", "watched", "watchlist", "reviews")
# Anything with rows is useless without a film title; this catches broken/partial CSVs.
NEEDS_NAME = ("diary", "ratings", "watched", "watchlist")

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 200


@dataclass
class Export:
    rows: dict[str, list[dict[str, str]]]
    source: Path
    files: list[str] = field(default_factory=list)
    modified: str | None = None
    fingerprint: str = ""
    notes: list[str] = field(default_factory=list)

    def file(self, name: str) -> list[dict[str, str]]:
        return self.rows.get(name, [])

    def meta(self) -> dict:
        return {"files": self.files, "export_modified": self.modified}


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _parse_csv(raw: bytes, name: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(_decode(raw), newline=""))
    headers = [(h or "").strip() for h in (reader.fieldnames or [])]
    if not headers:
        return []
    lowered = [h.lower() for h in headers]
    if name in NEEDS_NAME and "name" not in lowered:
        raise ToolError(errors.INVALID_EXPORT, f"{name}.csv is missing the Name column")

    rows: list[dict[str, str]] = []
    for raw_row in reader:
        clean = {
            key.strip().lower(): (value or "").strip()
            for key, value in raw_row.items()
            if key and isinstance(value, str)
        }
        if any(clean.values()):
            rows.append(clean)
    return rows


def _check_member(info: zipfile.ZipInfo) -> str:
    """Validate an archive member name and return its basename."""
    name = info.filename.replace("\\", "/")
    if "\x00" in name:
        raise ToolError(errors.INVALID_EXPORT, "Archive contains an invalid file name")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ToolError(errors.INVALID_EXPORT, "Archive contains an absolute path")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ToolError(errors.INVALID_EXPORT, "Archive contains a path traversal entry")
    if info.flag_bits & 0x1:
        raise ToolError(errors.INVALID_EXPORT, "Encrypted archives are not supported")
    if (info.external_attr >> 16) & 0o170000 == 0o120000:
        raise ToolError(errors.INVALID_EXPORT, "Archive contains a symlink")
    return parts[-1] if parts else ""


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    with zf.open(info) as handle:
        data = handle.read(MAX_MEMBER_BYTES + 1)
    if len(data) > MAX_MEMBER_BYTES:
        raise ToolError(errors.INVALID_EXPORT, "Archive member is too large")
    return data


def _from_zip(path: Path) -> dict[str, list[dict[str, str]]]:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_MEMBERS:
                raise ToolError(errors.INVALID_EXPORT, "Archive has too many files")
            total = 0
            wanted: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                basename = _check_member(info)
                if info.file_size > MAX_MEMBER_BYTES:
                    raise ToolError(errors.INVALID_EXPORT, "Archive member is too large")
                total += info.file_size
                if total > MAX_TOTAL_BYTES:
                    raise ToolError(errors.INVALID_EXPORT, "Archive expands beyond the size limit")
                stem, _, ext = basename.rpartition(".")
                if ext.lower() == "csv" and stem.lower() in KNOWN_FILES:
                    if stem.lower() in wanted:
                        # Two diary.csv in one archive: picking one silently would hide data.
                        raise ToolError(
                            errors.INVALID_EXPORT,
                            f"Archive contains more than one {stem.lower()}.csv",
                        )
                    wanted[stem.lower()] = info
            parsed: dict[str, list[dict[str, str]]] = {}
            actual_total = 0
            for name, info in wanted.items():
                data = _read_member(zf, info)
                actual_total += len(data)
                if actual_total > MAX_TOTAL_BYTES:
                    raise ToolError(errors.INVALID_EXPORT, "Archive expands beyond the size limit")
                parsed[name] = _parse_csv(data, name)
            return parsed
    except ToolError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError, RuntimeError) as exc:
        raise ToolError(errors.INVALID_EXPORT, "Letterboxd export ZIP is corrupted") from exc


def _from_dir(path: Path) -> dict[str, list[dict[str, str]]]:
    rows: dict[str, list[dict[str, str]]] = {}
    for child in sorted(path.iterdir()):
        # A symlinked CSV could point at any file on disk and would be shipped to the agent.
        if child.is_symlink() or not child.is_file() or child.suffix.lower() != ".csv":
            continue
        name = child.stem.lower()
        if name not in KNOWN_FILES:
            continue
        if child.stat().st_size > MAX_MEMBER_BYTES:
            raise ToolError(errors.INVALID_EXPORT, "CSV file is too large")
        rows[name] = _parse_csv(child.read_bytes(), name)
    return rows


def _from_csv(path: Path) -> dict[str, list[dict[str, str]]]:
    name = path.stem.lower()
    if name not in KNOWN_FILES:
        raise ToolError(
            errors.INVALID_EXPORT,
            "Single-file export must be one of: " + ", ".join(f"{n}.csv" for n in KNOWN_FILES),
        )
    if path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ToolError(errors.INVALID_EXPORT, "CSV file is too large")
    return {name: _parse_csv(path.read_bytes(), name)}


def fingerprint(path: Path) -> str:
    """Cheap change detector: size + mtime of the export (of every CSV for a folder)."""
    path = Path(path)
    if path.is_dir():
        parts = []
        for child in sorted(path.iterdir()):
            if child.is_symlink():
                continue
            if child.is_file() and child.suffix.lower() == ".csv" and child.stem.lower() in KNOWN_FILES:
                stat = child.stat()
                parts.append(f"{child.name}:{stat.st_size}:{stat.st_mtime_ns}")
        return "|".join(parts)
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def load_export(path: Path) -> Export:
    path = Path(path).expanduser()
    if path.is_dir():
        rows = _from_dir(path)
    elif zipfile.is_zipfile(path):
        if path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise ToolError(errors.INVALID_EXPORT, "Archive is larger than the 50 MB limit")
        rows = _from_zip(path)
    elif path.suffix.lower() == ".csv":
        rows = _from_csv(path)
    else:
        raise ToolError(
            errors.INVALID_EXPORT,
            "Export must be a Letterboxd ZIP, a folder of CSVs, or a single CSV file",
        )

    if not rows:
        raise ToolError(
            errors.INVALID_EXPORT,
            "No diary.csv, ratings.csv, watched.csv or watchlist.csv found in the export",
        )

    stat = path.stat()
    export = Export(
        rows=rows,
        source=path,
        files=sorted(f"{name}.csv" for name in rows),
        modified=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(timespec="seconds"),
        fingerprint=fingerprint(path),
    )
    log.info("loaded export: files=%d source=%s", len(rows), path.name)
    return export
