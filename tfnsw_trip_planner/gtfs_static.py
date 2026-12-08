"""Streaming reader for the route outline parts of a GTFS static timetable zip.

Zips can be tens of MB, so every member is read one CSV row at a time and only rows for the
requested routes are kept.
"""

from __future__ import annotations

import csv
import heapq
import io
import math
import os
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from .models.coordinate import Coordinate


@dataclass
class StopPoint:
    stop_id: str
    name: str
    coord: Coordinate


@dataclass
class RouteGeometry:
    route_id: str
    shapes: dict[str, list[Coordinate]] = field(default_factory=dict)
    trip_shapes: dict[str, str] = field(default_factory=dict)  # trip_id -> shape_id
    # Ordered stops of the first trip seen for each shape.
    shape_stops: dict[str, list[StopPoint]] = field(default_factory=dict)


@contextmanager
def _rows(zf: zipfile.ZipFile, name: str) -> Iterator[csv.DictReader[str]]:
    with zf.open(name) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
        yield csv.DictReader(text)


def trip_routes(zip_path: str | os.PathLike[str], trip_ids: Iterable[str]) -> dict[str, str]:
    """Map each requested ``trip_id`` to its ``route_id``; unknown trip ids are absent."""
    wanted = set(trip_ids)
    found: dict[str, str] = {}
    if not wanted:
        return found
    with zipfile.ZipFile(zip_path) as zf, _rows(zf, "trips.txt") as rows:
        for row in rows:
            trip_id = row["trip_id"]
            if trip_id in wanted:
                found[trip_id] = row["route_id"]
                if len(found) == len(wanted):
                    break
    return found


def read_routes(
    zip_path: str | os.PathLike[str],
    route_ids: Iterable[str],
    *,
    max_points: int = 200,
) -> dict[str, RouteGeometry]:
    """Read shapes, trip->shape links and ordered stops for the given routes."""
    wanted = set(route_ids)
    result: dict[str, RouteGeometry] = {}
    if not wanted:
        return result
    with zipfile.ZipFile(zip_path) as zf:
        shape_routes: dict[str, set[str]] = {}
        shape_first_trip: dict[str, str] = {}
        with _rows(zf, "trips.txt") as rows:
            for row in rows:
                route_id = row["route_id"]
                if route_id not in wanted:
                    continue
                geo = result.setdefault(route_id, RouteGeometry(route_id))
                shape_id = row.get("shape_id") or ""
                if not shape_id:
                    continue
                geo.trip_shapes[row["trip_id"]] = shape_id
                shape_routes.setdefault(shape_id, set()).add(route_id)
                shape_first_trip.setdefault(shape_id, row["trip_id"])
        if not result:
            return result

        raw_points: dict[str, list[tuple[int, Coordinate]]] = {}
        if shape_routes:
            with _rows(zf, "shapes.txt") as rows:
                for row in rows:
                    shape_id = row["shape_id"]
                    if shape_id in shape_routes:
                        raw_points.setdefault(shape_id, []).append(
                            (
                                int(row["shape_pt_sequence"]),
                                Coordinate(
                                    latitude=float(row["shape_pt_lat"]),
                                    longitude=float(row["shape_pt_lon"]),
                                ),
                            )
                        )
        for shape_id, pts in raw_points.items():
            pts.sort(key=lambda p: p[0])
            simplified = simplify_line([c for _, c in pts], max_points)
            for rid in shape_routes[shape_id]:
                result[rid].shapes[shape_id] = simplified
        del raw_points

        trip_shape = {trip: shape for shape, trip in shape_first_trip.items()}
        stop_seq: dict[str, list[tuple[int, str]]] = {}
        if trip_shape:
            with _rows(zf, "stop_times.txt") as rows:
                for row in rows:
                    trip_id = row["trip_id"]
                    if trip_id in trip_shape:
                        stop_seq.setdefault(trip_id, []).append(
                            (int(row["stop_sequence"]), row["stop_id"])
                        )
        wanted_stops = {sid for seq in stop_seq.values() for _, sid in seq}
        stop_info: dict[str, StopPoint] = {}
        if wanted_stops:
            with _rows(zf, "stops.txt") as rows:
                for row in rows:
                    stop_id = row["stop_id"]
                    if stop_id in wanted_stops and row.get("stop_lat") and row.get("stop_lon"):
                        stop_info[stop_id] = StopPoint(
                            stop_id=stop_id,
                            name=row.get("stop_name") or "",
                            coord=Coordinate(
                                latitude=float(row["stop_lat"]),
                                longitude=float(row["stop_lon"]),
                            ),
                        )
        for trip_id, seq in stop_seq.items():
            shape_id = trip_shape[trip_id]
            seq.sort(key=lambda s: s[0])
            stops_for_shape = [stop_info[sid] for _, sid in seq if sid in stop_info]
            for rid in shape_routes[shape_id]:
                result[rid].shape_stops[shape_id] = list(stops_for_shape)
    return result


def simplify_line(points: list[Coordinate], max_points: int) -> list[Coordinate]:
    """Reduce ``points`` to at most ``max_points`` keeping first and last.

    Uses Douglas-Peucker applied greedily: the segment whose farthest point deviates most is
    split first, until the point budget is spent. This keeps the most significant corners and
    gives a hard cap without having to guess a distance tolerance.
    """
    n = len(points)
    if n <= max_points or n <= 2:
        return list(points)
    if max_points < 2:
        raise ValueError("max_points must be at least 2")

    cos_lat = math.cos(math.radians(points[0].latitude))
    xy = [(p.longitude * cos_lat, p.latitude) for p in points]

    def farthest(lo: int, hi: int) -> tuple[float, int]:
        (x1, y1), (x2, y2) = xy[lo], xy[hi]
        dx, dy = x2 - x1, y2 - y1
        seg = dx * dx + dy * dy
        best, best_i = -1.0, lo
        for i in range(lo + 1, hi):
            px, py = xy[i]
            if seg == 0:
                d = (px - x1) ** 2 + (py - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg))
                d = (px - (x1 + t * dx)) ** 2 + (py - (y1 + t * dy)) ** 2
            if d > best:
                best, best_i = d, i
        return best, best_i

    keep = {0, n - 1}
    heap: list[tuple[float, int, int, int]] = []
    if n > 2:
        d, i = farthest(0, n - 1)
        heap.append((-d, i, 0, n - 1))
    while heap and len(keep) < max_points:
        _, i, lo, hi = heapq.heappop(heap)
        keep.add(i)
        for a, b in ((lo, i), (i, hi)):
            if b - a > 1:
                d, j = farthest(a, b)
                heapq.heappush(heap, (-d, j, a, b))
    return [points[i] for i in sorted(keep)]
