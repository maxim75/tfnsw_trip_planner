"""Tests for the streaming GTFS route reader."""

from __future__ import annotations

import zipfile
from pathlib import Path

from tfnsw_trip_planner import Coordinate
from tfnsw_trip_planner.gtfs_static import read_routes, simplify_line, trip_routes

ROUTES = "route_id,route_short_name\nR1,One\nR2,Two\n"
TRIPS = "route_id,service_id,trip_id,shape_id\nR1,s,t1,S1\nR1,s,t2,S1\nR1,s,t3,\nR2,s,t9,S9\n"
SHAPES = (
    "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
    "S1,-33.82,151.02,3\n"
    "S1,-33.80,151.00,1\n"
    "S1,-33.84,151.04,10\n"
    "S1,-33.81,151.01,2\n"
    "S1,-33.83,151.03,4\n"
    "S9,-34.00,151.00,1\n"
    "S9,-34.01,151.01,2\n"
)
STOP_TIMES = (
    "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    "t1,08:00:00,08:00:00,C,3\n"
    "t1,08:00:00,08:00:00,A,1\n"
    "t1,08:00:00,08:00:00,B,2\n"
    "t2,09:00:00,09:00:00,Z,1\n"
    "t9,08:00:00,08:00:00,Q,1\n"
)
STOPS = (
    "stop_id,stop_name,stop_lat,stop_lon\n"
    "A,Stop A,-33.80,151.00\n"
    "B,Stop B,-33.82,151.02\n"
    "C,Stop C,-33.84,151.04\n"
    "Z,Stop Z,-33.9,151.1\n"
)


def make_gtfs(tmp_path: Path, *, bom: bool = False) -> Path:
    path = tmp_path / "gtfs.zip"
    prefix = "﻿" if bom else ""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "routes.txt",
            prefix + ROUTES,
        )
        zf.writestr("trips.txt", prefix + TRIPS)
        zf.writestr("shapes.txt", prefix + SHAPES)
        zf.writestr("stop_times.txt", prefix + STOP_TIMES)
        zf.writestr("stops.txt", prefix + STOPS)
    return path


def test_reads_only_requested_route(tmp_path):
    geo = read_routes(make_gtfs(tmp_path), {"R1"})
    assert set(geo) == {"R1"}
    r = geo["R1"]
    assert r.trip_shapes == {"t1": "S1", "t2": "S1"}  # t3 has no shape
    assert [round(c.latitude, 4) for c in r.shapes["S1"]] == [
        -33.80,
        -33.81,
        -33.82,
        -33.83,
        -33.84,
    ]
    assert [s.stop_id for s in r.shape_stops["S1"]] == ["A", "B", "C"]
    assert r.shape_stops["S1"][0].name == "Stop A"


def test_bom_header(tmp_path):
    assert "R1" in read_routes(make_gtfs(tmp_path, bom=True), {"R1"})


def test_unknown_route_absent(tmp_path):
    assert read_routes(make_gtfs(tmp_path), {"NOPE"}) == {}


def test_trip_routes(tmp_path):
    zip_path = make_gtfs(tmp_path)
    assert trip_routes(zip_path, {"t1", "t9", "nope"}) == {"t1": "R1", "t9": "R2"}


def test_simplify_keeps_ends_and_limit():
    pts = [
        Coordinate(latitude=-33.8 - i * 1e-4, longitude=151.0 + (i % 7) * 1e-4) for i in range(1000)
    ]
    out = simplify_line(pts, 200)
    assert len(out) <= 200 and out[0] == pts[0] and out[-1] == pts[-1]


def test_simplify_short_line_unchanged():
    pts = [Coordinate(latitude=-33.8, longitude=151.0), Coordinate(latitude=-33.9, longitude=151.1)]
    assert simplify_line(pts, 200) == pts


def test_shape_shared_by_two_routes_goes_to_both(tmp_path):
    path = tmp_path / "shared.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("routes.txt", "route_id\nWST_1a\nWST_1b\n")
        zf.writestr(
            "trips.txt",
            "route_id,service_id,trip_id,shape_id\nWST_1a,s,t1,SH\nWST_1b,s,t2,SH\n",
        )
        zf.writestr(
            "shapes.txt",
            "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
            "SH,-33.80,151.00,1\nSH,-33.81,151.01,2\n",
        )
        zf.writestr(
            "stop_times.txt",
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "t1,08:00:00,08:00:00,A,1\nt2,09:00:00,09:00:00,A,1\n",
        )
        zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nA,Stop A,-33.80,151.00\n")
    geo = read_routes(path, {"WST_1a", "WST_1b"})
    for rid in ("WST_1a", "WST_1b"):
        assert len(geo[rid].shapes["SH"]) == 2
        assert [s.name for s in geo[rid].shape_stops["SH"]] == ["Stop A"]
