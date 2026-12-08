"""Spike: inspect how a departure joins to a live GTFS-RT vehicle. Not packaged.

Usage: python scripts/spike_realtime_join.py --stop <stop_id> --mode buses
Reads TFNSW_API_KEY from the environment (or .env). Never prints the key.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from tfnsw_trip_planner import TripPlannerClient

try:
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
except ImportError:  # pragma: no cover
    pass

SCHEDULE_URL = "https://api.transport.nsw.gov.au/v1/gtfs/schedule/"


def keys(label: str, obj: Any) -> None:
    if isinstance(obj, dict):
        print(f"  {label}: {sorted(obj.keys())}")
    else:
        print(f"  {label}: <{type(obj).__name__}>")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", required=True)
    ap.add_argument("--dest", help="optional destination stop id for a trip call")
    ap.add_argument("--mode", required=True)
    ap.add_argument("--dump-dir", help="write raw JSON here")
    args = ap.parse_args()

    client = TripPlannerClient(os.environ["TFNSW_API_KEY"])
    now = datetime.now(ZoneInfo("Australia/Sydney"))
    dm_params = {
        "mode": "direct",
        "type_dm": "stop",
        "name_dm": args.stop,
        "depArrMacro": "dep",
        "itdDate": now.strftime("%Y%m%d"),
        "itdTime": now.strftime("%H%M"),
        "TfNSWDM": "true",
    }
    dm = client._get("departure_mon", dm_params, result_key="stopEvents")
    events = dm.get("stopEvents") or []
    print(f"departure_mon: {len(events)} stop events")

    trip = None
    if args.dest:
        trip_params = {
            "depArrMacro": "dep",
            "itdDate": now.strftime("%Y%m%d"),
            "itdTime": now.strftime("%H%M"),
            "type_origin": "stop",
            "name_origin": args.stop,
            "type_destination": "stop",
            "name_destination": args.dest,
            "TfNSWTR": "true",
        }
        trip = client._get("trip", trip_params, result_key="journeys")
        print(f"trip: {len(trip.get('journeys') or [])} journeys")

    vehicles = client.vehicle_positions(args.mode)
    print(f"vehicle_positions({args.mode}): {len(vehicles)} vehicles")

    for i, ev in enumerate(events[:5]):
        print(f"--- stop event {i}")
        keys("stop event", ev)
        keys("properties", ev.get("properties"))
        t = ev.get("transportation") or {}
        keys("transportation", t)
        keys("transportation.properties", t.get("properties"))
        keys("location.properties", (ev.get("location") or {}).get("properties"))
        print(f"  transportation.id={t.get('id')} number={t.get('number')}")
        tp = t.get("properties") or {}
        ep = ev.get("properties") or {}
        labelled = {
            "transportation.properties.gtfsTripId": tp.get("gtfsTripId"),
            "transportation.properties.tripCode": tp.get("tripCode"),
            "properties.RealtimeTripId": ep.get("RealtimeTripId"),
            "properties.AVMSTripID": ep.get("AVMSTripID"),
        }
        print(f"  candidate trip ids: {labelled}")
        print(
            f"  realtimeStatus={ev.get('realtimeStatus')} isRealtimeControlled="
            f"{ev.get('isRealtimeControlled')} occupancy="
            f"{(ev.get('location') or {}).get('properties', {}).get('occupancy')}"
        )
        for label, cand in labelled.items():
            if not cand:
                continue
            for v in vehicles:
                if v.trip_id and v.trip_id == str(cand):
                    print(
                        f"  MATCH via {label}: vehicle {v.vehicle_id} trip={v.trip_id} "
                        f"route={v.route_id}"
                    )

    sess = requests.Session()
    sess.headers["Authorization"] = client._session.headers["Authorization"]
    paths = [args.mode]
    for p in paths:
        r = sess.head(SCHEDULE_URL + p, timeout=30, allow_redirects=True)
        print(
            f"HEAD schedule/{p}: {r.status_code} Content-Length={r.headers.get('Content-Length')}"
        )
        if r.headers.get("Content-Length") is None:
            with sess.get(SCHEDULE_URL + p, stream=True, timeout=30) as g:
                print(
                    f"GET(stream, not read) schedule/{p}: {g.status_code} "
                    f"Content-Length={g.headers.get('Content-Length')} "
                    f"type={g.headers.get('Content-Type')}"
                )

    ai = client._get(
        "add_info",
        {"filterDateValid": now.strftime("%d-%m-%Y"), "filterPublicationStatus": "current"},
    )
    cur = (ai.get("infos") or {}).get("current") or []
    for a in cur[:3]:
        keys("alert", a)

    if args.dump_dir:
        d = Path(args.dump_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / "departure_mon.json").write_text(json.dumps(dm, indent=1))
        if trip is not None:
            (d / "trip.json").write_text(json.dumps(trip, indent=1))
        (d / "add_info.json").write_text(json.dumps(ai, indent=1))


if __name__ == "__main__":
    main()
