"""Environment configuration and local profile resolution."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import errors
from .errors import ToolError


def _path(value: str) -> Path:
    return Path(os.path.expanduser(value)).resolve()


def _parse_profiles(raw: str) -> dict[str, Path]:
    """Accept JSON ({"name": "/path"}) or the compact form "name=/path,name2=/path2"."""
    if raw.lstrip().startswith("{"):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ToolError(errors.INVALID_ARGUMENT, "LETTERBOXD_PROFILES is not valid JSON") from exc
        if not isinstance(parsed, dict):
            raise ToolError(errors.INVALID_ARGUMENT, "LETTERBOXD_PROFILES must be a JSON object")
        return {str(k): _path(str(v)) for k, v in parsed.items()}

    profiles: dict[str, Path] = {}
    for chunk in raw.split(","):
        if not chunk.strip():
            continue
        name, sep, path = chunk.partition("=")
        if not sep or not name.strip() or not path.strip():
            raise ToolError(
                errors.INVALID_ARGUMENT,
                "LETTERBOXD_PROFILES must look like name=/path/export.zip or be a JSON object",
            )
        profiles[name.strip()] = _path(path.strip())
    return profiles


@dataclass(frozen=True)
class Settings:
    export_dir: Path
    cache_dir: Path
    profiles: dict[str, Path] = field(default_factory=dict)
    tmdb_api_key: str | None = None
    username: str | None = None
    export_path: Path | None = None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        profiles: dict[str, Path] = {}
        raw = (env.get("LETTERBOXD_PROFILES") or "").strip()
        if raw:
            profiles.update(_parse_profiles(raw))
        primary = (env.get("LETTERBOXD_EXPORT_PATH") or "").strip()
        if primary:
            profiles.setdefault("default", _path(primary))
        return cls(
            export_dir=_path(env.get("LETTERBOXD_EXPORT_DIR") or "~/letterboxd-exports"),
            cache_dir=_path(env.get("CACHE_DIR") or "~/.cache/letterboxd-mcp"),
            profiles=profiles,
            tmdb_api_key=(env.get("TMDB_API_KEY") or "").strip() or None,
            username=(env.get("LETTERBOXD_USERNAME") or "").strip() or None,
            export_path=_path(primary) if primary else None,
        )

    def export_for(self, profile: str | None = None) -> Path:
        """Resolve a profile name to an existing local export path."""
        name = (profile or "default").strip()
        path = self.profiles.get(name)
        if path is None:
            raise ToolError(
                errors.INVALID_PROFILE,
                f"Profile '{name}' is not configured. Set LETTERBOXD_EXPORT_PATH "
                "or LETTERBOXD_PROFILES.",
            )
        if not path.exists():
            raise ToolError(errors.EXPORT_NOT_FOUND, "Letterboxd export file was not found")
        if not (path.is_file() or path.is_dir()):
            raise ToolError(errors.EXPORT_NOT_FOUND, "Letterboxd export path is not a file or folder")
        return path

    def profile_names(self) -> list[str]:
        return sorted(self.profiles)
