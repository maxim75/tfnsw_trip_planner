"""ServiceAlert model."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_SYDNEY_TZ = ZoneInfo("Australia/Sydney")


@dataclass
class ServiceAlert:
    subtitle: str
    url: str
    last_modification: datetime | None
    affected_stops: list[dict]
    affected_lines: list[dict]

    @classmethod
    def from_dict(cls, data: dict) -> ServiceAlert:
        modified_str: Any = (data.get("timestamps") or {}).get("lastModification")
        modified: datetime | None
        try:
            modified = datetime.fromisoformat(modified_str.replace("Z", "+00:00"))
            modified = modified.astimezone(_SYDNEY_TZ)
        except (AttributeError, TypeError, ValueError):
            modified = None

        affected = data.get("affected") or {}
        return cls(
            subtitle=data.get("subtitle", ""),
            url=data.get("url", ""),
            last_modification=modified,
            affected_stops=affected.get("stops") or [],
            affected_lines=affected.get("lines") or [],
        )

    def __repr__(self) -> str:
        return f"ServiceAlert(subtitle={self.subtitle!r})"
