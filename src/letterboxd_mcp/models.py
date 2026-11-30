"""Shared response models: one envelope shape for every tool."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorBody(BaseModel):
    code: str
    message: str


class Metadata(BaseModel):
    source: str = "local_export"
    cached: bool = False
    partial: bool = False
    files: list[str] = Field(default_factory=list)
    export_modified: str | None = None
    notes: list[str] = Field(default_factory=list)


class Envelope(BaseModel):
    success: bool
    data: Any = None
    error: ErrorBody | None = None
    metadata: Metadata


class MovieRow(BaseModel):
    """Shape of one `movies` item for export_recommendations_csv (Letterboxd import columns)."""

    model_config = ConfigDict(extra="allow")

    Title: str | None = Field(default=None, description="Film title")
    Year: int | None = Field(default=None, description="Release year, four digits")
    tmdbID: int | None = Field(default=None, description="TMDB movie id, required by Letterboxd import")


def ok(data: Any, metadata: Metadata | dict[str, Any] | None = None) -> dict[str, Any]:
    return Envelope(
        success=True, data=data, error=None, metadata=_meta(metadata)
    ).model_dump()


def fail(
    code: str,
    message: str,
    metadata: Metadata | dict[str, Any] | None = None,
) -> dict[str, Any]:
    return Envelope(
        success=False,
        data=None,
        error=ErrorBody(code=code, message=message),
        metadata=_meta(metadata),
    ).model_dump()


def _meta(metadata: Metadata | dict[str, Any] | None) -> Metadata:
    if metadata is None:
        return Metadata()
    if isinstance(metadata, Metadata):
        return metadata
    allowed = Metadata.model_fields.keys()
    return Metadata(**{k: v for k, v in metadata.items() if k in allowed})
