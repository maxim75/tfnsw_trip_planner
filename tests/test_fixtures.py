"""Parse the recorded API responses end to end."""

from __future__ import annotations

import json
from pathlib import Path

from tfnsw_trip_planner import Leg, ServiceAlert, StopEvent, TransportMode

FIX = Path(__file__).parent / "fixtures"


def test_departure_fixture_has_trip_ids():
    data = json.loads((FIX / "departure_mon_sample.json").read_text())
    events = [StopEvent.from_dict(e) for e in data["stopEvents"]]
    assert any(e.realtime_trip_id for e in events)


def test_trip_fixture_has_leg_trip_id():
    data = json.loads((FIX / "trip_sample.json").read_text())
    legs = [Leg.from_dict(leg) for j in data["journeys"] for leg in j["legs"]]
    assert any(leg.realtime_trip_id for leg in legs if leg.mode != TransportMode.WALK)


def test_alert_fixture_parses():
    data = json.loads((FIX / "add_info_sample.json").read_text())
    alerts = [ServiceAlert.from_dict(a) for a in data["infos"]["current"]]
    assert alerts and all(a.id for a in alerts)
