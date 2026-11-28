"""Error codes and the exception tools use internally."""

from __future__ import annotations

# Stable codes: clients may branch on these, so never rename one.
EXPORT_NOT_FOUND = "EXPORT_NOT_FOUND"
INVALID_EXPORT = "INVALID_EXPORT"
INVALID_PROFILE = "INVALID_PROFILE"
RSS_UNAVAILABLE = "RSS_UNAVAILABLE"
TMDB_UNAVAILABLE = "TMDB_UNAVAILABLE"
TMDB_RATE_LIMITED = "TMDB_RATE_LIMITED"
INVALID_ARGUMENT = "INVALID_ARGUMENT"
FILE_ACCESS_DENIED = "FILE_ACCESS_DENIED"
FILE_ALREADY_EXISTS = "FILE_ALREADY_EXISTS"
INTERNAL_ERROR = "INTERNAL_ERROR"


class ToolError(Exception):
    """Raised by core code; converted to the MCP error envelope at the tool boundary."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
