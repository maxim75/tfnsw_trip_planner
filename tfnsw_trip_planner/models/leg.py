"""Leg model."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .coordinate import Coordinate
from .enums import TransportMode
from .hint import Hint
from .service_alert import ServiceAlert
from .stop import Stop
from .transport import Transport
from .travel_in_cars import TravelInCars


@dataclass
class Leg:
    """A single leg of a journey."""

    duration: int  # seconds
    origin: Stop
    destination: Stop
    transportation: Transport
    stop_sequence: list[Stop]
    coords: list[Coordinate]
    infos: list[ServiceAlert]
    hints: list[Hint]
    properties: dict[str, Any] = field(default_factory=dict)
    is_realtime: bool = False
    realtime_trip_id: str | None = None
    is_cancelled: bool = False
    occupancy: str | None = None

    @classmethod
    def from_dict(cls, data: dict) -> Leg:
        origin = Stop.from_dict(data.get("origin") or {})
        destination = Stop.from_dict(data.get("destination") or {})
        transport_props = (data.get("transportation") or {}).get("properties") or {}
        stop_sequence = [Stop.from_dict(s) for s in data.get("stopSequence") or []]
        # Occupancy of the boarding stop: first stop in the sequence, else the origin.
        boarding_props = stop_sequence[0].properties if stop_sequence else {}
        return cls(
            duration=data.get("duration") or 0,
            origin=origin,
            destination=destination,
            transportation=Transport.from_dict(data.get("transportation") or {}),
            stop_sequence=stop_sequence,
            coords=[c for item in data.get("coords") or [] if (c := Coordinate.from_list(item))],
            infos=[ServiceAlert.from_dict(a) for a in data.get("infos") or []],
            hints=[Hint.from_dict(h) for h in data.get("hints") or []],
            properties=data.get("properties") or {},
            is_realtime=bool(origin.departure_estimated or destination.arrival_estimated),
            realtime_trip_id=transport_props.get("RealtimeTripId") or None,
            is_cancelled=bool(data.get("isCancelled"))
            or "TRIP_CANCELLED" in (data.get("realtimeStatus") or []),
            occupancy=(
                boarding_props.get("occupancy") or origin.properties.get("occupancy") or None
            ),
        )

    @property
    def mode(self) -> TransportMode:
        return self.transportation.mode

    @property
    def low_floor_vehicle(self) -> bool:
        return self.properties.get("PlanLowFloorVehicle") == "1"

    @property
    def wheelchair_accessible_vehicle(self) -> bool:
        return self.properties.get("PlanWheelChairAccess") == "1"

    @property
    def travel_in_cars(self) -> TravelInCars | None:
        return TravelInCars.from_properties(self.origin.properties)

    def __repr__(self) -> str:
        return (
            f"Leg(mode={self.mode}, "
            f"from={self.origin.disassembled_name!r}, "
            f"to={self.destination.disassembled_name!r}, "
            f"duration={self.duration // 60}min)"
        )
