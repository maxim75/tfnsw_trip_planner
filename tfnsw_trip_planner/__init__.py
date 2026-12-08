"""TfNSW Trip Planner API - Python Client Library"""

from .client import TripPlannerClient
from .exceptions import APIError, NetworkError, RateLimitError, TripPlannerError
from .gtfs_static import RouteGeometry, StopPoint, read_routes, simplify_line, trip_routes
from .models import (
    Coordinate,
    CyclingProfile,
    Journey,
    Leg,
    Location,
    ServiceAlert,
    Stop,
    StopEvent,
    Transport,
    TransportMode,
    ValidityPeriod,
    VehiclePosition,
)

__all__ = [
    "TripPlannerClient",
    "Location",
    "Journey",
    "Leg",
    "StopEvent",
    "ServiceAlert",
    "Stop",
    "Transport",
    "Coordinate",
    "CyclingProfile",
    "TransportMode",
    "ValidityPeriod",
    "VehiclePosition",
    "TripPlannerError",
    "APIError",
    "RateLimitError",
    "NetworkError",
    "RouteGeometry",
    "StopPoint",
    "read_routes",
    "simplify_line",
    "trip_routes",
]

__version__ = "1.5.1"
