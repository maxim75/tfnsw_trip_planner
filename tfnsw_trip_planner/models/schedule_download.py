"""ScheduleDownload model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class ScheduleDownload:
    """Result of a completed GTFS schedule download."""

    path: Path
    etag: str | None
    last_modified: str | None
    size: int
