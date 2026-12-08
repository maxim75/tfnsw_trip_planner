"""ServiceAlert model."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .validity_period import ValidityPeriod

_SYDNEY_TZ = ZoneInfo("Australia/Sydney")


@dataclass
class ServiceAlert:
    subtitle: str
    url: str
    last_modification: datetime | None
    affected_stops: list[dict]
    affected_lines: list[dict]
    id: str = ""
    priority: str = ""
    alert_type: str = ""
    validity: list[ValidityPeriod] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)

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
            id=data.get("id") or "",
            priority=data.get("priority") or "",
            alert_type=data.get("type") or "",
            properties=data.get("properties") or {},
            validity=[
                ValidityPeriod.from_dict(v)
                for v in (data.get("timestamps") or {}).get("validity") or []
                if isinstance(v, dict)
            ],
        )

    def is_active_between(self, start: datetime, end: datetime) -> bool:
        """True if any validity period overlaps [start, end); no periods means active.

        start and end must be timezone-aware.
        """
        if not self.validity:
            return True
        return any(
            (p.start is None or p.start < end) and (p.end is None or p.end > start)
            for p in self.validity
        )

    def __repr__(self) -> str:
        return f"ServiceAlert(subtitle={self.subtitle!r})"
