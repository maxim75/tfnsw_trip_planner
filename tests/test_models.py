"""Model parsing from rapidJSON-shaped dicts."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tfnsw_trip_planner import Journey, Leg, ServiceAlert, StopEvent, TransportMode
from tfnsw_trip_planner.models import TravelInCars

SYDNEY = ZoneInfo("Australia/Sydney")


def leg(dep: str, arr: str, duration: int, product_class: int = 1, **origin_extra: object) -> dict:
    return {
        "duration": duration,
        "origin": {"departureTimePlanned": dep, "disassembledName": "A", **origin_extra},
        "destination": {"arrivalTimePlanned": arr, "disassembledName": "B"},
        "transportation": {"product": {"class": product_class, "name": "x", "iconId": 1}},
    }


class TestTransportMode:
    def test_metro_is_recognised(self):
        # Sydney Metro is product class 2 ("Sydney Metro Network").
        assert TransportMode.from_class(2) is TransportMode.METRO

    def test_unknown_class(self):
        assert TransportMode.from_class(12345) is TransportMode.UNKNOWN

    def test_metro_leg_summary(self):
        j = Journey.from_dict(
            {"legs": [leg("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z", 600, product_class=2)]}
        )
        assert j.legs[0].mode is TransportMode.METRO
        assert j.summary == "Metro"


class TestJourney:
    def test_total_duration_includes_transfer_wait(self):
        # 10 min train, 5 min wait, 20 min bus: door-to-door is 35 min, not 30.
        j = Journey.from_dict(
            {
                "legs": [
                    leg("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z", 600, product_class=1),
                    leg("2026-01-01T00:15:00Z", "2026-01-01T00:35:00Z", 1200, product_class=5),
                ]
            }
        )
        assert j.total_duration == 35 * 60
        assert j.summary == "Train → Bus"
        assert "duration=35min" in repr(j)

    def test_total_duration_uses_realtime_estimates(self):
        data = leg("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z", 600)
        data["destination"]["arrivalTimeEstimated"] = "2026-01-01T00:13:00Z"
        assert Journey.from_dict({"legs": [data]}).total_duration == 13 * 60

    def test_total_duration_falls_back_to_leg_sum(self):
        j = Journey.from_dict({"legs": [{"duration": 120}, {"duration": 60}]})
        assert j.departure_time is None
        assert j.total_duration == 180

    def test_empty(self):
        j = Journey.from_dict({})
        assert (j.departure_time, j.arrival_time, j.total_duration) == (None, None, 0)

    def test_times_are_sydney_local(self):
        j = Journey.from_dict({"legs": [leg("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z", 600)]})
        assert j.departure_time == datetime(2026, 1, 1, 11, 0, tzinfo=SYDNEY)
        assert j.departure_time.tzinfo == SYDNEY


class TestLeg:
    def test_realtime_and_properties(self):
        data = leg("2026-01-01T00:00:00Z", "2026-01-01T00:10:00Z", 600)
        data["origin"]["departureTimeEstimated"] = "2026-01-01T00:01:00Z"
        data["properties"] = {"PlanLowFloorVehicle": "1", "PlanWheelChairAccess": "0"}
        data["coords"] = [[-33.8, 151.2], [1.0], [-33.9, 151.3]]
        result = Leg.from_dict(data)
        assert result.is_realtime
        assert result.low_floor_vehicle
        assert not result.wheelchair_accessible_vehicle
        assert len(result.coords) == 2  # malformed coordinate dropped

    def test_travel_in_cars(self):
        data = leg(
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:10:00Z",
            600,
            properties={"NumberOfCars": "8", "TravelInCarsFrom": "1", "TravelInCarsTo": "4"},
        )
        tic = Leg.from_dict(data).travel_in_cars
        assert tic == TravelInCars(number_of_cars=8, from_car=1, to_car=4, message="")

    def test_realtime_trip_cancel_occupancy(self):
        leg_ = Leg.from_dict(
            {
                "isCancelled": True,
                "transportation": {"properties": {"RealtimeTripId": "T1_9"}},
                "origin": {"properties": {"occupancy": "MANY_SEATS"}},
            }
        )
        assert leg_.realtime_trip_id == "T1_9"
        assert leg_.is_cancelled is True
        assert leg_.occupancy == "MANY_SEATS"

    def test_occupancy_prefers_first_stop_in_sequence(self):
        leg_ = Leg.from_dict(
            {
                "origin": {"properties": {"occupancy": "MANY_SEATS"}},
                "stopSequence": [{"properties": {"occupancy": "STANDING_ONLY"}}, {}],
            }
        )
        assert leg_.occupancy == "STANDING_ONLY"

    def test_cancelled_via_realtime_status(self):
        assert Leg.from_dict({"realtimeStatus": ["MONITORED", "TRIP_CANCELLED"]}).is_cancelled
        assert not Leg.from_dict({"realtimeStatus": None}).is_cancelled

    def test_construct_with_pre_1_6_fields_only(self):
        from tfnsw_trip_planner.models import Stop, Transport

        leg_ = Leg(
            duration=60,
            origin=Stop.from_dict({}),
            destination=Stop.from_dict({}),
            transportation=Transport.from_dict({}),
            stop_sequence=[],
            coords=[],
            infos=[],
            hints=[],
        )
        assert leg_.properties == {}
        assert leg_.realtime_trip_id is None and leg_.is_cancelled is False
        assert leg_.occupancy is None and leg_.is_realtime is False

    def test_new_fields_absent(self):
        leg_ = Leg.from_dict({})
        assert (leg_.realtime_trip_id, leg_.is_cancelled, leg_.occupancy) == (None, False, None)


class TestStopEvent:
    def test_realtime_trip_cancel_occupancy(self):
        ev = StopEvent.from_dict(
            {
                "isCancelled": True,
                "properties": {"RealtimeTripId": "1234567_20261209_A"},
                "location": {"properties": {"occupancy": "FEW_SEATS"}},
            }
        )
        assert ev.realtime_trip_id == "1234567_20261209_A"
        assert ev.is_cancelled is True
        assert ev.occupancy == "FEW_SEATS"

    def test_cancelled_via_realtime_status(self):
        assert StopEvent.from_dict({"realtimeStatus": ["TRIP_CANCELLED"]}).is_cancelled
        assert not StopEvent.from_dict({"realtimeStatus": None}).is_cancelled

    def test_construct_with_pre_1_6_fields_only(self):
        from tfnsw_trip_planner.models import Stop, Transport

        ev = StopEvent(
            location=Stop.from_dict({}),
            transportation=Transport.from_dict({}),
            departure_planned=None,
            departure_estimated=None,
            onwards_locations=[],
        )
        assert ev.properties == {}
        assert ev.realtime_trip_id is None and ev.is_cancelled is False
        assert ev.occupancy is None

    def test_new_fields_null_tolerant(self):
        ev = StopEvent.from_dict({"properties": None, "location": {"properties": None}})
        assert ev.realtime_trip_id is None
        assert ev.is_cancelled is False
        assert ev.occupancy is None

    def test_estimated_wins_over_planned(self):
        ev = StopEvent.from_dict(
            {
                "departureTimePlanned": "2026-01-01T00:00:00Z",
                "departureTimeEstimated": "2026-01-01T00:02:00Z",
                "transportation": {"number": "T1", "destination": {"name": "Penrith"}},
            }
        )
        assert ev.is_realtime
        assert ev.departure_time == datetime(2026, 1, 1, 11, 2, tzinfo=SYDNEY)
        assert ev.transportation.destination_name == "Penrith"

    def test_minutes_until_departure(self):
        soon = (datetime.now(tz=SYDNEY) + timedelta(minutes=10, seconds=30)).isoformat()
        ev = StopEvent.from_dict({"departureTimePlanned": soon})
        assert not ev.is_realtime
        assert ev.minutes_until_departure in (9, 10)

    def test_departed_clamps_to_zero(self):
        ev = StopEvent.from_dict({"departureTimePlanned": "2020-01-01T00:00:00Z"})
        assert ev.minutes_until_departure == 0

    def test_null_fields(self):
        ev = StopEvent.from_dict(
            {"location": None, "transportation": None, "onwardLocations": None}
        )
        assert ev.departure_time is None
        assert ev.minutes_until_departure is None
        assert ev.travel_in_cars() == []


class TestServiceAlert:
    def test_properties_exposed(self):
        a = ServiceAlert.from_dict({"properties": {"announcementType": "serviceChange"}})
        assert a.properties == {"announcementType": "serviceChange"}
        assert ServiceAlert.from_dict({"properties": None}).properties == {}

    def test_parses_timestamp_and_affected(self):
        alert = ServiceAlert.from_dict(
            {
                "subtitle": "Lift outage",
                "url": "https://example.invalid/a",
                "timestamps": {"lastModification": "2026-01-01T00:00:00Z"},
                "affected": {"stops": [{"id": "200060"}], "lines": None},
            }
        )
        assert alert.last_modification == datetime(2026, 1, 1, 11, 0, tzinfo=SYDNEY)
        assert alert.affected_stops == [{"id": "200060"}]
        assert alert.affected_lines == []

    def test_bad_timestamp(self):
        for value in ("not a date", 12345):
            alert = ServiceAlert.from_dict({"timestamps": {"lastModification": value}})
            assert alert.last_modification is None

    def test_id_priority_type_validity(self):
        a = ServiceAlert.from_dict(
            {
                "id": "ems-123",
                "priority": "high",
                "type": "lineInfo",
                "timestamps": {
                    "validity": [{"from": "2026-12-09T19:00:00Z", "to": "2026-12-10T03:00:00Z"}]
                },
            }
        )
        assert (a.id, a.priority, a.alert_type) == ("ems-123", "high", "lineInfo")
        assert a.validity[0].start == datetime(2026, 12, 10, 6, 0, tzinfo=SYDNEY)
        assert a.is_active_between(
            datetime(2026, 12, 10, 7, tzinfo=SYDNEY), datetime(2026, 12, 10, 9, tzinfo=SYDNEY)
        )
        assert not a.is_active_between(
            datetime(2026, 12, 10, 17, tzinfo=SYDNEY), datetime(2026, 12, 10, 19, tzinfo=SYDNEY)
        )

    def test_open_ended_validity(self):
        a = ServiceAlert.from_dict({"timestamps": {"validity": [{"from": "2026-12-01T00:00:00Z"}]}})
        assert a.validity[0].end is None
        assert a.is_active_between(
            datetime(2027, 1, 1, tzinfo=SYDNEY), datetime(2027, 1, 2, tzinfo=SYDNEY)
        )

    def test_is_open_end_flag_clears_end(self):
        a = ServiceAlert.from_dict(
            {
                "timestamps": {
                    "validity": [
                        {
                            "from": "2026-12-01T00:00:00Z",
                            "to": "2500-12-31T00:00:00Z",
                            "isOpenEnd": True,
                        }
                    ]
                }
            }
        )
        assert a.validity[0].end is None

    def test_no_validity_is_active(self):
        a = ServiceAlert.from_dict({"timestamps": {"validity": None}})
        assert a.validity == []
        assert a.is_active_between(
            datetime(2026, 1, 1, tzinfo=SYDNEY), datetime(2026, 1, 2, tzinfo=SYDNEY)
        )

    def test_garbled_validity_timestamps(self):
        a = ServiceAlert.from_dict({"timestamps": {"validity": [{"from": 12345, "to": {"x": 1}}]}})
        assert a.validity[0].start is None
        assert a.validity[0].end is None

    def test_non_dict_validity_entries_skipped(self):
        a = ServiceAlert.from_dict(
            {"timestamps": {"validity": [None, {"from": "2026-12-01T00:00:00Z"}]}}
        )
        assert len(a.validity) == 1
