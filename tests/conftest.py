from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from letterboxd_mcp.cache import Cache
from letterboxd_mcp.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        export_dir=tmp_path / "out",
        cache_dir=tmp_path / "cache",
        profiles={"default": FIXTURES, "friend": FIXTURES / "friend"},
    )


@pytest.fixture
def cache(tmp_path: Path) -> Cache:
    return Cache(tmp_path / "cache")


@pytest.fixture
def zip_factory(tmp_path: Path):
    def build(files: dict[str, bytes], name: str = "export.zip") -> Path:
        path = tmp_path / name
        with zipfile.ZipFile(path, "w") as zf:
            for member, data in files.items():
                zf.writestr(member, data)
        return path

    return build
