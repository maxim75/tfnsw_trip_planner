# TfNSW Trip Planner — Python Client

A clean, idiomatic Python library for the [Transport for NSW Trip Planning APIs](https://opendata.transport.nsw.gov.au/data/dataset/trip-planner-apis).

---

## Installation

```bash
pip install tfnsw-trip-planner
# with live vehicle positions (GTFS-Realtime):
pip install "tfnsw-trip-planner[realtime]"
```

Requires Python 3.10 or newer. The only runtime dependency is `requests`
(plus `tzdata` on Windows, which has no system timezone database).

```python
from tfnsw_trip_planner import TripPlannerClient
```

---

## Getting an API Key

The API key is free. You get one from the TfNSW Open Data portal:

1. **Create an account** at <https://opendata.transport.nsw.gov.au/data/user/register> (or [log in](https://opendata.transport.nsw.gov.au/data/user/login) if you already have one).
2. **Create an Application**: from your account menu open **Applications → Create Application**, give it a name, and select the API products you need. At minimum add **Trip Planner**. For live vehicle positions (example 11) also add **Public Transport – Realtime Vehicle Positions**.
3. **Copy the API key** shown for that application. The same key authenticates every endpoint in this library.

For GTFS timetable downloads (example 12) also add **Public Transport – Timetables – For Realtime**.

> **Note:** Each *API product* must be added to your application separately. If a call returns `401`/`403`, the most common cause is that the relevant product (e.g. Realtime Vehicle Positions) isn't enabled on your key yet.

Pass the key when constructing the client:

```python
client = TripPlannerClient(api_key="YOUR_API_KEY")
```

Avoid hard-coding the key in source — read it from the environment instead:

```python
import os

client = TripPlannerClient(api_key=os.environ["TFNSW_API_KEY"])
```

---

## Quick Start

```python
from tfnsw_trip_planner import TripPlannerClient

client = TripPlannerClient(api_key="YOUR_API_KEY")
```

> Don't have a key yet? See [Getting an API Key](#getting-an-api-key) above.

---

## Examples

### 1. Find a Stop

```python
locations = client.find_stop("Circular Quay")
for loc in locations:
    print(loc.name, loc.id, loc.coord)

# Get the best single match
best = client.best_stop("Domestic Airport")
print(best.id, best.name)
```

### 2. Plan a Trip

```python
from datetime import datetime

journeys = client.plan_trip(
    origin_id="10101331",  # Domestic Airport Station
    destination_id="10102027",  # Manly Wharf
)

for journey in journeys:
    print(journey)
    # Journey(legs=3, duration=61min, summary='Train → Walk → Bus')

    print(f"  Depart : {journey.departure_time}")
    print(f"  Arrive : {journey.arrival_time}")
    print(f"  Route  : {journey.summary}")
    print(f"  Takes  : {journey.total_duration // 60} min (including transfer waits)")
```

`plan_trip` returns an empty list when no route exists, and raises `APIError`
when the API rejects the request (an invalid stop ID or date, or an origin too
close to the destination).

### 3. Arrive By a Specific Time

```python
from datetime import datetime

# Plan a trip that arrives by 6 PM today
arrive_by = datetime.now().replace(hour=18, minute=0)
journeys = client.plan_trip(
    origin_id="10101331",
    destination_id="10102027",
    when=arrive_by,
    arrive_by=True,
)
```

### 4. Directions from GPS Location

```python
journeys = client.plan_trip_from_coordinate(
    latitude=-33.884080,
    longitude=151.206290,
    destination_id="10102027",
)
```

### 5. Wheelchair-Accessible Trips Only

```python
journeys = client.plan_trip(
    origin_id="10101331",
    destination_id="10102027",
    wheelchair=True,
)

for journey in journeys:
    for leg in journey.legs:
        print(f"  {leg.transportation.number}")
        print(f"    Low-floor vehicle     : {leg.low_floor_vehicle}")
        print(f"    Wheelchair accessible : {leg.wheelchair_accessible_vehicle}")
        print(f"    Origin accessible     : {leg.origin.wheelchair_access}")
        print(f"    Destination accessible: {leg.destination.wheelchair_access}")
```

### 6. Cycling Trip

```python
from tfnsw_trip_planner import CyclingProfile

journeys = client.plan_cycling_trip(
    origin_id="10101331",
    destination_id="10102027",
    profile=CyclingProfile.MODERATE,
    bike_only=True,
)
```

### 7. Upcoming Departures (Departure Board)

```python
departures = client.get_departures("10101331")  # Domestic Airport

for event in departures:
    mins = event.minutes_until_departure
    rt = "⚡" if event.is_realtime else "🕐"
    print(
        f"{rt} {mins:>3}m  {event.transportation.number:>8}  → {event.transportation.destination_name}"
    )

# From a specific platform only
departures = client.get_departures("10101331", platform_id="202091")
```

### 8. Travel in Cars (Train Car Guidance)

```python
departures = client.get_departures("10101331")
for event in departures:
    for tic in event.travel_in_cars():
        print(
            f"Train has {tic.number_of_cars} cars. "
            f"Board cars {tic.from_car}–{tic.to_car} ({tic.message})"
        )
```

### 9. Service Alerts

```python
alerts = client.get_alerts()
for alert in alerts:
    print(alert.subtitle)
    print(f"  Affected stops: {len(alert.affected_stops)}")
    print(f"  Affected lines: {len(alert.affected_lines)}")

# Alerts for a specific stop
alerts = client.get_alerts(stop_id="10111010")  # Central Station
```

### 10. Nearby Stops / Opal Resellers

```python
# Stops within 500m
nearby = client.find_nearby(latitude=-33.884080, longitude=151.206290, radius_m=500)
for loc in nearby:
    print(loc.name, loc.properties.get("distance"), "m")

# Opal resellers within 1km (draw class 74)
resellers = client.find_nearby(
    latitude=-33.884080, longitude=151.206290, radius_m=1000, draw_class=74
)
for r in resellers:
    print(r.name, r.coord)
```

### 11. Live Vehicle Positions (GTFS-Realtime)

Get the **exact GPS location** of vehicles in real time (latitude/longitude,
bearing, speed) — as opposed to the real-time *timing* estimates returned by the
trip/departure endpoints.

This uses the separate GTFS-Realtime Vehicle Positions feed. You must subscribe
to that API product on the [Open Data portal](https://opendata.transport.nsw.gov.au)
(the same API key is used), and install the optional dependency:

```bash
pip install tfnsw-trip-planner[realtime]
```

```python
# mode is appended to the vehiclepos/ endpoint — see client.VEHICLE_POSITION_MODES
buses = client.vehicle_positions("buses")

for v in buses[:5]:
    print(
        f"{v.vehicle_id}  route={v.route_id}  "
        f"{v.latitude:.5f},{v.longitude:.5f}  "
        f"bearing={v.bearing}  @ {v.timestamp}"
    )

# Other feeds: "nswtrains", "metro", "ferries/sydneyferries",
#              "lightrail/cbdandsoutheast", "lightrail/newcastle", ...
ferries = client.vehicle_positions("ferries/sydneyferries")
```

**Filtering by route.** Each feed returns *every* vehicle for that mode (the
buses feed is ~1,000 vehicles), so filter client-side. For buses `route_id` is
formatted `<prefix>_<routeShortName>` (e.g. `2459_422`), so you can match on the
suffix. This does **not** hold for trains (`WST_1a`) or light rail (`IWLR-191`).

```python
buses = client.vehicle_positions("buses")
on_992 = [b for b in buses if b.route_id and b.route_id.split("_")[-1] == "992"]
```

When you already know the departure, prefer an exact join: a vehicle's `trip_id`
equals `StopEvent.realtime_trip_id` (and `Leg.realtime_trip_id`), so no route
matching is needed:

```python
dep = client.get_departures("10101331")[0]
vehicle = next((v for v in buses if v.trip_id == dep.realtime_trip_id), None)
```

> Vehicles without a current GPS fix report `latitude`/`longitude` of `0.0` —
> filter those out if you're plotting positions.

### 12. Route Outlines from GTFS Timetables

Draw a route's path and stops by joining a departure's `realtime_trip_id` to the
GTFS static timetable. Needs the **Public Transport – Timetables – For Realtime**
product on your key. The zip can be tens of MB; it is streamed to disk, and
`gtfs_static` reads it one CSV row at a time (stdlib only).

```python
from tfnsw_trip_planner import read_routes, trip_routes

client.download_schedule("lightrail/innerwest", "lr.zip")  # see client.SCHEDULE_PATHS

deps = client.get_departures("204089")  # 204089 is a light rail stop (Lilyfield)
trip_id = deps[0].realtime_trip_id if deps else None
route_id = trip_routes("lr.zip", {trip_id}).get(trip_id) if trip_id else None
if route_id:  # skip unmonitored departures and trips missing from the zip
    geo = read_routes("lr.zip", {route_id})[route_id]
    shape_id = geo.trip_shapes.get(trip_id)  # None if the trip has no shape
    if shape_id:
        print(len(geo.shapes[shape_id]), "points")  # list[Coordinate]
```

Re-download cheaply with the previous result's `etag` / `last_modified`
(`None` is returned on HTTP 304). Pass `max_bytes=` to abort oversized downloads
with `ScheduleTooLargeError`; the server sends no `Content-Length`, so the size
is not known up front.

---

## Using as a Context Manager

```python
with TripPlannerClient(api_key="YOUR_KEY") as client:
    journeys = client.plan_trip("10101331", "10102027")
```

A client wraps one `requests.Session`, so if you run it in a thread pool (for
example Home Assistant's executor), serialise calls per client. Schedule downloads
can take minutes, so use a separate client for `download_schedule` so it does not
block polling. Concurrent downloads to the same `dest` are not supported.

---

## API Reference

### `TripPlannerClient`

| Method | Description |
|---|---|
| `find_stop(query, ...)` | Search stops/POIs by name |
| `find_stop_by_id(stop_id)` | Look up a stop by its ID |
| `best_stop(query)` | Return the top-matching stop |
| `plan_trip(origin_id, destination_id, ...)` | Plan a journey |
| `plan_trip_from_coordinate(lat, lon, dest_id, ...)` | Trip from GPS coordinate |
| `plan_cycling_trip(origin_id, dest_id, ...)` | Cycling trip |
| `get_departures(stop_id, ...)` | Upcoming departures from a stop |
| `get_alerts(...)` | Service alerts |
| `find_nearby(lat, lon, ...)` | POIs near a coordinate |
| `vehicle_positions(mode, version=None)` | Live vehicle GPS positions (GTFS-Realtime) |
| `download_schedule(path, dest, *, etag=None, last_modified=None, max_bytes=None)` | Stream a GTFS schedule zip to disk; returns `ScheduleDownload`, or `None` on 304 |

### GTFS static helpers

Stdlib-only readers for a schedule zip from `download_schedule` (also exported from the package).

| Function | Description |
|---|---|
| `trip_routes(zip_path, trip_ids)` | Map each `trip_id` to its `route_id`; unknown ids are absent |
| `read_routes(zip_path, route_ids, *, max_points=200)` | Read shapes, trip-to-shape links and ordered stops per route; returns `dict[route_id, RouteGeometry]` |
| `simplify_line(points, max_points)` | Reduce a list of `Coordinate` to at most `max_points`, keeping the first and last |

Constructor: `TripPlannerClient(api_key, timeout=30, session=None, *, max_retries=2, backoff_factor=0.5)`.

### Key Models

| Model | Key Attributes |
|---|---|
| `Location` | `id`, `name`, `type`, `coord`, `modes`, `is_best` |
| `Journey` | `legs`, `departure_time`, `arrival_time`, `total_duration` (seconds, door-to-door), `summary` |
| `Leg` | `mode`, `origin`, `destination`, `duration`, `stop_sequence`, `coords`, `infos`, `realtime_trip_id`, `is_cancelled`, `occupancy` |
| `Stop` | `id`, `name`, `departure_time`, `arrival_time`, `wheelchair_access` |
| `Transport` | `number`, `mode`, `destination_name` |
| `StopEvent` | `transportation`, `departure_time`, `is_realtime`, `minutes_until_departure`, `properties`, `realtime_trip_id`, `is_cancelled`, `occupancy` |
| `ServiceAlert` | `id`, `priority`, `alert_type`, `subtitle`, `url`, `affected_stops`, `affected_lines`, `validity`, `is_active_between(start, end)` |
| `ValidityPeriod` | `start`, `end` (alert validity window) |
| `ScheduleDownload` | `path`, `etag`, `last_modified`, `size` |
| `RouteGeometry` | `route_id`, `shapes`, `trip_shapes`, `shape_stops` (from `read_routes`) |
| `StopPoint` | `stop_id`, `name`, `coord` |
| `TravelInCars` | `number_of_cars`, `from_car`, `to_car`, `message` |
| `VehiclePosition` | `vehicle_id`, `route_id`, `trip_id`, `latitude`, `longitude`, `bearing`, `speed`, `timestamp`, `coord` |

### `CyclingProfile` Enum

| Value | Description |
|---|---|
| `CyclingProfile.EASIER` | Avoids hills and busy roads |
| `CyclingProfile.MODERATE` | Intermediate — occasional hills |
| `CyclingProfile.MORE_DIRECT` | Fastest route, steeper hills allowed |

### `TransportMode` Enum

`TRAIN`, `METRO`, `LIGHT_RAIL`, `BUS`, `COACH`, `FERRY`, `SCHOOL_BUS`, `WALK`, `WALK_ALT`, `CYCLE`, `ON_DEMAND`, `UNKNOWN`

---

## Error Handling

```python
from tfnsw_trip_planner import APIError, NetworkError, RateLimitError

try:
    journeys = client.plan_trip("10101331", "10102027")
except NetworkError as e:
    print("Network problem:", e)
except RateLimitError as e:
    print("Rate limited; retry after", e.retry_after, "s")
except APIError as e:
    print(f"API error {e.status_code} (code {e.code}):", e)
```

All exceptions subclass `TripPlannerError`.

| Exception | Raised when |
|---|---|
| `NetworkError` | Connection failure, timeout or broken response, after retries (or on the first failure for `download_schedule`) |
| `RateLimitError` | HTTP 429 persists after retries, or `Retry-After` is over 30 s |
| `APIError` | Any other non-2xx status, an unparseable body, or an API-reported error such as an invalid stop (then `status_code` is 200 and `code` holds the API's error code) |
| `ScheduleTooLargeError` | A `download_schedule` body would exceed `max_bytes` |

Network errors, HTTP 429 and 502/503/504 are retried with exponential backoff
(`backoff_factor * 2 ** attempt`, honouring `Retry-After`). Set `max_retries=0`
to disable this.
