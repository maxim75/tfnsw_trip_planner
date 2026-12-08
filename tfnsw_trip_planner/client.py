"""Main HTTP client for the TfNSW Trip Planner APIs."""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests
from requests import Response, Session

from .exceptions import APIError, NetworkError, RateLimitError, ScheduleTooLargeError
from .models import (
    Coordinate,
    CyclingProfile,
    Journey,
    Location,
    ScheduleDownload,
    ServiceAlert,
    StopEvent,
    VehiclePosition,
)

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.transport.nsw.gov.au/v1/tp/"
_GTFS_VEHICLEPOS_URL_TEMPLATE = "https://api.transport.nsw.gov.au/{version}/gtfs/vehiclepos/"
_GTFS_SCHEDULE_URL = "https://api.transport.nsw.gov.au/v1/gtfs/schedule/"
_SYDNEY_TZ = ZoneInfo("Australia/Sydney")

_COMMON_PARAMS: dict[str, str] = {
    "outputFormat": "rapidJSON",
    "coordOutputFormat": "EPSG:4326",
}

#: HTTP statuses worth retrying: rate limiting and transient gateway errors.
_RETRY_STATUSES = frozenset({429, 502, 503, 504})
#: Longest ``Retry-After`` the client will sleep for. A longer one (e.g. a
#: daily quota reset) is raised straight away rather than blocking the caller.
_MAX_RETRY_AFTER = 30.0


def _to_sydney(dt: datetime) -> datetime:
    """Ensure a datetime is expressed in Sydney local time.

    Aware datetimes are converted; naive datetimes are assumed to already
    be Sydney local time and are tagged accordingly.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_SYDNEY_TZ)
    return dt.astimezone(_SYDNEY_TZ)


def _when_params(when: datetime | None) -> dict[str, str]:
    """Return the ``itdDate``/``itdTime`` params for *when* (defaults to now)."""
    dt = _to_sydney(when or datetime.now(tz=_SYDNEY_TZ))
    return {"itdDate": dt.strftime("%Y%m%d"), "itdTime": dt.strftime("%H%M")}


def _bool(value: bool) -> str:
    """Render a Python bool as the API's lowercase ``"true"``/``"false"``."""
    return "true" if value else "false"


def _retry_after(response: Response) -> float | None:
    """Parse a ``Retry-After`` header (delta-seconds or HTTP-date) into seconds."""
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, (when - datetime.now(tz=when.tzinfo)).total_seconds())


def _network_error(exc: requests.RequestException, timeout: float) -> NetworkError:
    if isinstance(exc, requests.Timeout):
        return NetworkError(f"Request timed out after {timeout}s")
    if isinstance(exc, requests.ConnectionError):
        return NetworkError(f"Connection error: {exc}")
    return NetworkError(f"Request failed: {exc}")


def _raise_for_system_errors(data: dict[str, Any], status_code: int) -> None:
    """Raise :class:`APIError` for ``{"type": "error"}`` entries in ``systemMessages``.

    The API answers 200 for invalid input. Only call this when the result list is empty.
    """
    messages = data.get("systemMessages") or []
    errors = [m for m in messages if isinstance(m, dict) and m.get("type") == "error"]
    if not errors:
        return
    text = "; ".join(str(m.get("text") or f"code {m.get('code')}") for m in errors)
    code = errors[0].get("code")
    raise APIError(
        f"API error: {text}",
        status_code=status_code,
        code=code if isinstance(code, int) else None,
    )


class TripPlannerClient:
    """
    Python client for the Transport for NSW Trip Planning APIs.

    Parameters
    ----------
    api_key : str
        Your TfNSW Open Data API key (passed as the ``Authorization`` header).
    timeout : float
        HTTP request timeout in seconds (default 30).
    session : requests.Session, optional
        Inject a custom ``requests.Session`` (useful for testing).
    max_retries : int
        How many times to retry a request that failed with a network error,
        HTTP 429 or a 502/503/504 (default 2). ``0`` disables retries.
    backoff_factor : float
        Base delay in seconds for exponential backoff between retries
        (``backoff_factor * 2 ** attempt``; default 0.5). A ``Retry-After``
        header from the server takes precedence.

    Example
    -------
    >>> client = TripPlannerClient(api_key="your_key_here")
    >>> locations = client.find_stop("Circular Quay")
    >>> journeys = client.plan_trip(
    ...     origin_id="10101331",
    ...     destination_id="10102027",
    ... )
    """

    #: GTFS schedule zip paths verified live (HEAD 200). ``schedule/complete`` does not exist.
    SCHEDULE_PATHS: tuple[str, ...] = (
        "sydneytrains",
        "metro",
        "buses",
        "buses/SBSC006",
        "buses/ReplacementBus",
        "ferries/sydneyferries",
        "lightrail/innerwest",
    )

    def __init__(
        self,
        api_key: str,
        timeout: float = 30,
        session: Session | None = None,
        *,
        max_retries: int = 2,
        backoff_factor: float = 0.5,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self._session = session or requests.Session()
        self._session.headers.update({"Authorization": f"apikey {api_key}"})

    def _request(self, url: str, params: dict[str, Any] | None = None) -> Response:
        """GET *url* with retries, raising on network errors and non-2xx responses."""
        logger.debug("GET %s?%s", url, urlencode(params or {}))
        for attempt in range(self.max_retries + 1):
            final = attempt == self.max_retries
            backoff = self.backoff_factor * (2**attempt)
            try:
                response = self._session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if final:
                    raise _network_error(exc, self.timeout) from exc
                logger.debug("Retrying %s after %s (attempt %d)", url, exc, attempt + 1)
                time.sleep(backoff)
                continue

            if response.status_code in _RETRY_STATUSES and not final:
                retry_after = _retry_after(response)
                delay = backoff if retry_after is None else retry_after
                if delay <= _MAX_RETRY_AFTER:
                    logger.debug(
                        "Retrying %s after HTTP %d in %.1fs", url, response.status_code, delay
                    )
                    time.sleep(delay)
                    continue

            if response.status_code == 429:
                raise RateLimitError(
                    f"Rate limit or quota exceeded: {response.text[:200]}",
                    retry_after=_retry_after(response),
                )
            if not response.ok:
                raise APIError(
                    f"API error {response.status_code}: {response.text[:200]}",
                    status_code=response.status_code,
                )
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _get(
        self, endpoint: str, params: dict[str, Any], *, result_key: str | None = None
    ) -> dict[str, Any]:
        """GET a trip-planning endpoint and return its parsed JSON object.

        If *result_key* is given and that list is empty or missing, any
        ``systemMessages`` errors in the body are raised as :class:`APIError`.
        """
        response = self._request(_BASE_URL + endpoint, {**_COMMON_PARAMS, **params})
        try:
            data = response.json()
        except ValueError as exc:
            raise APIError(
                f"Invalid JSON response: {exc}", status_code=response.status_code
            ) from exc
        if not isinstance(data, dict):
            raise APIError(
                f"Unexpected response: expected a JSON object, got {type(data).__name__}",
                status_code=response.status_code,
            )
        if result_key is not None and not data.get(result_key):
            _raise_for_system_errors(data, response.status_code)
        return data

    def find_stop(
        self,
        query: str,
        location_type: str = "any",
        max_results: int = 10,
        *,
        tfnsw_sf: bool = True,
    ) -> list[Location]:
        """
        Search for stops, POIs and addresses by name.

        Parameters
        ----------
        query : str
            Free-text search term (e.g. ``"Circular Quay"``).
        location_type : str
            Filter by location type. ``"any"`` returns everything;
            ``"stop"`` returns only stops.
        max_results : int
            Maximum number of results to return (default 10).
        tfnsw_sf : bool
            Enable TfNSW-specific filtering (default ``True``).

        Returns
        -------
        list[Location]
            Locations sorted by ``match_quality`` (best first).
        """
        # type_sf=any because a specific type returns nothing for free text; filter below.
        # No result_key: stop_finder emits an "error" (-8011) even on success.
        data = self._get(
            "stop_finder",
            {
                "type_sf": "any",
                "name_sf": query,
                "anyMaxSizeHitList": max_results if location_type == "any" else max_results * 5,
                "TfNSWSF": _bool(tfnsw_sf),
                "odvSugMacro": 1,
            },
        )
        locations = [Location.from_dict(loc) for loc in data.get("locations") or []]
        if location_type != "any":
            locations = [loc for loc in locations if loc.type.value == location_type]
        return sorted(locations, key=lambda loc: loc.match_quality, reverse=True)[:max_results]

    def find_stop_by_id(self, stop_id: str) -> Location | None:
        """
        Look up a stop by its numeric ID.

        Returns ``None`` if no matching stop is found.
        """
        locations = self.find_stop(stop_id, location_type="stop", max_results=1)
        return locations[0] if locations else None

    def best_stop(self, query: str) -> Location | None:
        """
        Return the single best-matching location for *query*.

        Equivalent to ``find_stop(query)[0]`` with ``isBest`` priority.
        """
        locations = self.find_stop(query)
        return next((loc for loc in locations if loc.is_best), locations[0] if locations else None)

    def plan_trip(
        self,
        origin_id: str,
        destination_id: str,
        *,
        when: datetime | None = None,
        arrive_by: bool = False,
        origin_type: str = "stop",
        destination_type: str = "stop",
        realtime: bool = True,
        wheelchair: bool = False,
    ) -> list[Journey]:
        """
        Plan a trip between two locations.

        Parameters
        ----------
        origin_id : str
            Stop ID (or coordinate string) for the origin.
        destination_id : str
            Stop ID (or coordinate string) for the destination.
        when : datetime, optional
            Search date/time. Defaults to now.
        arrive_by : bool
            If ``True`` the time is treated as an *arrival* time instead
            of a departure time.
        origin_type : str
            ``"stop"`` (default) or ``"coord"``.
        destination_type : str
            ``"stop"`` (default) or ``"coord"``.
        realtime : bool
            Include real-time estimates (default ``True``).
        wheelchair : bool
            Only return wheelchair-accessible journeys.

        Returns
        -------
        list[Journey]
            Empty if no route was found.

        Raises
        ------
        APIError
            If the API rejects the request, e.g. an invalid stop ID or date,
            or an origin too close to the destination.
        """
        params: dict[str, Any] = {
            "depArrMacro": "arr" if arrive_by else "dep",
            **_when_params(when),
            "type_origin": origin_type,
            "name_origin": origin_id,
            "type_destination": destination_type,
            "name_destination": destination_id,
            "TfNSWTR": _bool(realtime),
        }
        if wheelchair:
            params["wheelchair"] = "on"

        data = self._get("trip", params, result_key="journeys")
        return [Journey.from_dict(j) for j in data.get("journeys") or []]

    def plan_trip_from_coordinate(
        self,
        latitude: float,
        longitude: float,
        destination_id: str,
        *,
        when: datetime | None = None,
        arrive_by: bool = False,
        realtime: bool = True,
        wheelchair: bool = False,
    ) -> list[Journey]:
        """
        Plan a trip from the given GPS coordinate to a destination stop.

        Parameters
        ----------
        latitude, longitude : float
            User's current GPS position.
        destination_id : str
            Stop ID of the destination.
        """
        coord_str = Coordinate(latitude=latitude, longitude=longitude).to_api_string()
        return self.plan_trip(
            origin_id=coord_str,
            destination_id=destination_id,
            origin_type="coord",
            when=when,
            arrive_by=arrive_by,
            realtime=realtime,
            wheelchair=wheelchair,
        )

    def plan_cycling_trip(
        self,
        origin_id: str,
        destination_id: str,
        *,
        profile: CyclingProfile = CyclingProfile.MODERATE,
        when: datetime | None = None,
        bike_only: bool = True,
        max_time_minutes: int = 240,
        cycle_speed: int = 16,
    ) -> list[Journey]:
        """
        Plan a cycling trip (optionally combined with transit).

        Parameters
        ----------
        origin_id, destination_id : str
            Stop IDs for origin and destination.
        profile : CyclingProfile
            One of ``EASIER``, ``MODERATE``, ``MORE_DIRECT``.
        when : datetime, optional
            Departure time (defaults to now).
        bike_only : bool
            ``True`` for a bike-only trip; ``False`` allows the bike
            to be used as one leg of a multi-modal trip.
        max_time_minutes : int
            Maximum trip duration in minutes (default 240).
        cycle_speed : int
            Cycling speed in km/h (default 16).
        """
        elev_fac_map = {
            CyclingProfile.EASIER: 0,
            CyclingProfile.MODERATE: 50,
            CyclingProfile.MORE_DIRECT: 100,
        }
        params: dict[str, Any] = {
            "depArrMacro": "dep",
            **_when_params(when),
            "type_origin": "stop",
            "name_origin": origin_id,
            "type_destination": "stop",
            "name_destination": destination_id,
            "TfNSWTR": "true",
            "cycleSpeed": cycle_speed,
            "computeMonomodalTripBicycle": 1 if bike_only else 0,
            "maxTimeBicycle": max_time_minutes,
            "onlyITBicycle": 1,
            "useElevationData": 1,
            "bikeProfSpeed": profile.value,
            "elevFac": elev_fac_map[profile],
        }
        data = self._get("trip", params, result_key="journeys")
        return [Journey.from_dict(j) for j in data.get("journeys") or []]

    def get_departures(
        self,
        stop_id: str,
        *,
        when: datetime | None = None,
        platform_id: str | None = None,
        realtime: bool = True,
    ) -> list[StopEvent]:
        """
        List upcoming departures from a stop or platform.

        Parameters
        ----------
        stop_id : str
            The stop or platform ID.
        when : datetime, optional
            Base departure time (defaults to now).
        platform_id : str, optional
            Narrow results to a specific platform ID.
        realtime : bool
            Include real-time data (default ``True``).

        Returns
        -------
        list[StopEvent]

        Raises
        ------
        APIError
            If the API rejects the request (e.g. an invalid date).
        """
        params: dict[str, Any] = {
            "mode": "direct",
            "type_dm": "stop",
            "name_dm": stop_id,
            "depArrMacro": "dep",
            **_when_params(when),
            "TfNSWDM": _bool(realtime),
        }
        if platform_id:
            params["name_dm"] = platform_id
            params["nameKey_dm"] = "$USEPOINT$"

        data = self._get("departure_mon", params, result_key="stopEvents")
        return [StopEvent.from_dict(e) for e in data.get("stopEvents") or []]

    def get_alerts(
        self,
        *,
        when: datetime | None = None,
        stop_id: str | None = None,
        current_only: bool = True,
    ) -> list[ServiceAlert]:
        """
        Retrieve service alerts.

        Parameters
        ----------
        when : datetime, optional
            Filter by this date (defaults to today).
        stop_id : str, optional
            Only return alerts relevant to this stop.
        current_only : bool
            Exclude historic/inactive alerts (default ``True``).

        Returns
        -------
        list[ServiceAlert]
        """
        dt = _to_sydney(when or datetime.now(tz=_SYDNEY_TZ))
        params: dict[str, Any] = {"filterDateValid": dt.strftime("%d-%m-%Y")}
        if current_only:
            params["filterPublicationStatus"] = "current"
        if stop_id:
            params["itdLPxx_selStop"] = stop_id

        data = self._get("add_info", params)
        infos = data.get("infos") or {}
        alerts_raw = list(infos.get("current") or [])
        if not current_only:
            alerts_raw += infos.get("historic") or []
        return [ServiceAlert.from_dict(a) for a in alerts_raw]

    #: Valid ``type_1`` values for :meth:`find_nearby`.
    NEARBY_TYPES: tuple[str, ...] = (
        "GIS_POINT",  # Generic point of interest (default)
        "STOP",  # Public transport stops
        "POI",  # Points of interest
        "BUS_POINT",  # Bus stops only
        "TRAIN_POINT",  # Train stations only
        "FERRY_POINT",  # Ferry wharves only
        "LIGHTRAIL_POINT",  # Light rail stops only
    )

    def find_nearby(
        self,
        latitude: float,
        longitude: float,
        *,
        radius_m: int = 500,
        type_1: str = "GIS_POINT",
        draw_class: int | None = None,
    ) -> list[Location]:
        """
        Find stops, POIs or other locations near a coordinate.

        Parameters
        ----------
        latitude, longitude : float
            Centre of the search area.
        radius_m : int
            Search radius in metres (default 500).
        type_1 : str
            Location type filter, one of ``NEARBY_TYPES`` (default ``"GIS_POINT"``).
        draw_class : int, optional
            Draw class filter (e.g. ``74`` for Opal resellers).

        Returns
        -------
        list[Location]
        """
        params: dict[str, Any] = {
            "coord": Coordinate(latitude=latitude, longitude=longitude).to_api_string(),
            "type_1": type_1,
            "radius_1": radius_m,
            "inclFilter": 1,
        }
        if draw_class is not None:
            params["inclDrawClasses_1"] = draw_class

        data = self._get("coord", params)
        return [Location.from_dict(loc) for loc in data.get("locations") or []]

    #: Common ``mode`` values for :meth:`vehicle_positions`. Any path accepted
    #: by the ``gtfs/vehiclepos/`` endpoint works; region bus feeds take a
    #: region suffix (e.g. ``"regionbuses/southerntablelands"``).
    VEHICLE_POSITION_MODES: tuple[str, ...] = (
        "buses",
        "ferries/sydneyferries",
        "lightrail/cbdandsoutheast",
        "lightrail/innerwest",
        "lightrail/newcastle",
        "lightrail/parramatta",
        "metro",
        "nswtrains",
        "sydneytrains",
    )

    #: Feeds TfNSW superseded with v2; they 404 on v1, so v2 is requested automatically.
    #: ``metro`` answers on both and stays on v1 by default; pass ``version="v2"`` for
    #: the newer metro feed.
    VEHICLE_POSITION_V2_MODES: frozenset[str] = frozenset({"sydneytrains", "lightrail/innerwest"})

    def vehicle_positions(self, mode: str, *, version: str | None = None) -> list[VehiclePosition]:
        """
        Fetch live vehicle positions from the GTFS-Realtime feed.

        Returns each vehicle's reported GPS location, not timing estimates.
        Requires ``pip install tfnsw-trip-planner[realtime]``.

        Parameters
        ----------
        mode : str
            Feed path under ``vehiclepos/``; see ``VEHICLE_POSITION_MODES``.
        version : str, optional
            ``"v1"`` or ``"v2"``. Defaults to v2 for ``VEHICLE_POSITION_V2_MODES``,
            otherwise v1.

        Returns
        -------
        list[VehiclePosition]
        """
        try:
            from google.transit import gtfs_realtime_pb2
        except ImportError as exc:  # pragma: no cover - import guard
            raise ImportError(
                "vehicle_positions() requires the 'gtfs-realtime-bindings' package. "
                "Install it with: pip install tfnsw-trip-planner[realtime]"
            ) from exc

        feed_path = mode.strip("/")
        if version is None:
            version = "v2" if feed_path in self.VEHICLE_POSITION_V2_MODES else "v1"
        url = _GTFS_VEHICLEPOS_URL_TEMPLATE.format(version=version) + feed_path
        feed = gtfs_realtime_pb2.FeedMessage()
        try:
            feed.ParseFromString(self._request(url).content)
        except Exception as exc:  # protobuf raises DecodeError
            raise APIError(f"Failed to parse GTFS-Realtime feed: {exc}") from exc
        return [p for e in feed.entity if (p := VehiclePosition.from_entity(e))]

    def download_schedule(
        self,
        path: str,
        dest: str | os.PathLike[str],
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        max_bytes: int | None = None,
        chunk_size: int = 1 << 20,
    ) -> ScheduleDownload | None:
        """Stream a GTFS schedule zip to *dest* without holding it in memory.

        *path* is a schedule path such as ``"sydneytrains"`` (see
        :attr:`SCHEDULE_PATHS`). The body is written to ``<dest>.part`` and renamed
        to *dest* only once complete, so a failure never leaves a partial *dest*.

        Pass the previous ``etag`` / ``last_modified`` to make the request
        conditional; ``None`` is returned on HTTP 304 (nothing written).

        The server sends no ``Content-Length``, so the size is unknown up front:
        *max_bytes* aborts the download (and removes the partial file) with
        :class:`ScheduleTooLargeError` once that many bytes would be exceeded.

        The streamed body is attempted once (no retries); retrying is the caller's call.

        Raises
        ------
        NetworkError, APIError, RateLimitError, ScheduleTooLargeError
        OSError
            If *dest*'s directory is missing or unwritable. Also a single attempt.
        """
        url = _GTFS_SCHEDULE_URL + path
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        dest_path = Path(dest)
        part = dest_path.with_name(dest_path.name + ".part")
        logger.debug("GET (stream) %s", url)
        response: Response | None = None
        try:
            try:
                response = self._session.get(
                    url, headers=headers, stream=True, timeout=self.timeout
                )
                if response.status_code == 304:
                    return None
                if response.status_code == 429:
                    raise RateLimitError(
                        f"Rate limit or quota exceeded: {response.text[:200]}",
                        retry_after=_retry_after(response),
                    )
                if not response.ok:
                    raise APIError(
                        f"API error {response.status_code}: {response.text[:200]}",
                        status_code=response.status_code,
                    )
                size = 0
                with open(part, "wb") as fh:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if max_bytes is not None and size > max_bytes:
                            raise ScheduleTooLargeError(
                                f"Schedule '{path}' exceeds the {max_bytes}-byte limit"
                            )
                        fh.write(chunk)
                os.replace(part, dest_path)
            except requests.RequestException as exc:
                raise _network_error(exc, self.timeout) from exc
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        finally:
            if response is not None:
                response.close()
        return ScheduleDownload(
            path=dest_path,
            etag=response.headers.get("ETag"),
            last_modified=response.headers.get("Last-Modified"),
            size=size,
        )

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self._session.close()

    def __enter__(self) -> TripPlannerClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"TripPlannerClient(base_url={_BASE_URL!r})"
