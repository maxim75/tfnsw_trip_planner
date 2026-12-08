"""ValidityPeriod model."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

_SYDNEY_TZ = ZoneInfo("Australia/Sydney")


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(_SYDNEY_TZ)
    except (AttributeError, ValueError, TypeError):
        return None


@dataclass
class ValidityPeriod:
    """A period during which a service alert applies. None means unbounded."""

    start: datetime | None
    end: datetime | None

    @classmethod
    def from_dict(cls, data: dict) -> ValidityPeriod:
        # An open end is flagged with isOpenEnd and a far-future "to" placeholder.
        end = None if data.get("isOpenEnd") else _parse_dt(data.get("to"))
        return cls(start=_parse_dt(data.get("from")), end=end)
