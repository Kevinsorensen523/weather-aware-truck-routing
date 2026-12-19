"""Trip timeline (ETAs, truck speed, rest stops), road grouping, departure advice and NWS alerts."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from rest_framework.test import APIClient

from routing.services import alerts, departures
from routing.services.osrm import group_roads
from routing.services.risk_engine import RouteRiskInput
from routing.services.trip_timeline import (
    BREAK_SECONDS,
    REST_SECONDS,
    STOP_BREAK,
    STOP_REST,
    DriveSegment,
    build_timeline,
    segments_from_steps,
)
from tests.conftest import (
    NWS_ALERTS_URL,
    OPEN_METEO_URL,
    future_departure,
    nws_alert_feature,
    nws_callback,
    register_happy_path,
)

HOUR = 3600.0
PLAN_URL = "/api/routes/plan/"
TIME_FORMAT = "%Y-%m-%dT%H:%M"


@pytest.fixture
def client():
    return APIClient()


def plan_payload(**overrides):
    body = {
        "origin": "Chicago, IL",
        "destination": "St. Louis, MO",
        "departure_datetime": future_departure().isoformat(),
        "load_weight_lb": 30000,
        "sampling_interval_miles": 25,
    }
    return {**body, **overrides}


class TestTimeline:
    def test_speed_differs_per_segment(self):
        # 10 mi of city at 30 mph, then 120 mi of interstate at 60 mph.
        timeline = build_timeline(
            [DriveSegment(0, 10, 20 * 60), DriveSegment(10, 130, 2 * HOUR)], rest_breaks=False
        )
        assert timeline.elapsed_at(10) == pytest.approx(20 * 60)
        assert timeline.elapsed_at(70) == pytest.approx(20 * 60 + HOUR)
        assert timeline.speed_at(5) == 30.0
        assert timeline.speed_at(100) == 60.0

    def test_truck_speed_cap_slows_fast_car_segments(self):
        # The car profile says 75 mph; a truck capped at 65 mph needs longer.
        timeline = build_timeline([DriveSegment(0, 150, 2 * HOUR)], max_speed_mph=65, rest_breaks=False)
        assert timeline.total_seconds == pytest.approx(150 / 65 * HOUR)
        assert timeline.speed_at(75) == 65.0

    def test_no_stops_on_a_short_trip(self):
        timeline = build_timeline([DriveSegment(0, 300, 5 * HOUR)])
        assert timeline.stops == ()
        assert timeline.total_seconds == pytest.approx(5 * HOUR)

    def test_break_after_8_hours_and_rest_after_11(self):
        # 60 mph for 900 mi = 15 h of driving.
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)])
        assert [(s.kind, round(s.mile)) for s in timeline.stops] == [(STOP_BREAK, 480), (STOP_REST, 660)]
        assert timeline.driving_seconds == pytest.approx(15 * HOUR)
        assert timeline.total_seconds == pytest.approx(15 * HOUR + BREAK_SECONDS + REST_SECONDS)

    def test_eta_after_a_stop_includes_it(self):
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)])
        # Arrival at the break mile is before the break; later miles include it.
        assert timeline.elapsed_at(480) == pytest.approx(8 * HOUR)
        assert timeline.elapsed_at(540) == pytest.approx(9 * HOUR + BREAK_SECONDS)
        assert timeline.driving_at(540) == pytest.approx(9 * HOUR)
        assert timeline.elapsed_at(720) == pytest.approx(12 * HOUR + BREAK_SECONDS + REST_SECONDS)

    def test_rest_breaks_can_be_disabled(self):
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)], rest_breaks=False)
        assert timeline.stops == ()
        assert timeline.total_seconds == pytest.approx(15 * HOUR)

    def test_no_stop_exactly_at_arrival(self):
        assert build_timeline([DriveSegment(0, 480, 8 * HOUR)]).stops == ()

    def test_step_miles_are_scaled_to_geometry_miles(self):
        segments = segments_from_steps([(50, HOUR), (0, 5), (50, HOUR)], total_miles=101, fallback_seconds=0)
        assert len(segments) == 2
        assert segments[0].to_mile == pytest.approx(50.5)
        assert segments[-1].to_mile == 101

    def test_without_steps_one_segment_at_average_speed(self):
        assert segments_from_steps([], 100, 7200) == (DriveSegment(0.0, 100, 7200),)


class TestRoadGrouping:
    def test_groups_by_route_number_and_folds_ramps(self):
        steps = [
            {"name": "Main Street", "distance": 1609.344, "duration": 120},
            {"name": "", "distance": 804.672, "duration": 30},  # on-ramp
            {"name": "Eisenhower Highway", "ref": "I 70", "distance": 160934.4, "duration": 5400},
            {"name": "Kansas Turnpike", "ref": "I 70; US 40", "distance": 80467.2, "duration": 2700},
            {"name": "Oak Street", "distance": 1609.344, "duration": 120},
        ]
        roads = group_roads(steps)
        assert [r.road for r in roads] == ["Main Street", "I-70", "Oak Street"]
        assert (roads[0].from_mile, roads[0].to_mile) == (0.0, 1.5)
        assert (roads[1].from_mile, roads[1].to_mile) == (1.5, 151.5)
        assert roads[1].names == ("Eisenhower Highway", "Kansas Turnpike")

    def test_no_steps_no_roads(self):
        assert group_roads([]) == ()


def _risk_input(route_id, severe=0.0, no_travel=0.0):
    miles = {"Low": 100.0, "Moderate": 0.0, "High": 0.0, "Severe": severe, "No Travel": no_travel, "Unknown": 0.0}
    return RouteRiskInput(route_id=route_id, duration_seconds=HOUR, segment_miles=miles)


class TestDepartures:
    def test_suggests_the_earliest_strictly_safer_time(self):
        by_offset = {0: 40.0, 3: 20.0, 6: 0.0, 12: 0.0, 24: 10.0}
        options = departures.evaluate_departures(lambda h: [_risk_input(0, severe=by_offset[h])])
        assert departures.best_departure(options).offset_hours == 6
        assert departures.departure_advice(options, lambda rid: f"Route {rid}") == (
            "Leaving 6 h later is safer: Severe miles drop from 40 to 0 (best route then: Route 0)."
        )

    def test_requested_time_wins_ties(self):
        options = departures.evaluate_departures(lambda h: [_risk_input(0)])
        assert departures.best_departure(options).offset_hours == 0
        assert "already the safest" in departures.departure_advice(options, str)

    def test_no_travel_now_but_clear_later(self):
        options = departures.evaluate_departures(lambda h: [_risk_input(0, no_travel=30.0 if h < 12 else 0.0)])
        assert departures.best_departure(options).offset_hours == 12
        assert "becomes available" in departures.departure_advice(options, str)

    def test_never_eligible(self):
        options = departures.evaluate_departures(lambda h: [_risk_input(0, no_travel=5.0)])
        assert "None of the departure times" in departures.departure_advice(options, str)


class TestAlerts:
    def test_merges_points_into_mile_ranges_sorted_by_severity(self, mocked):
        def alert_fn(lat, lon):
            found = [nws_alert_feature("minor", "Wind Advisory", "Minor")]
            if lat >= 40:
                found.append(nws_alert_feature("severe", "Blizzard Warning", "Severe"))
            return found

        mocked.add_callback(responses.GET, NWS_ALERTS_URL, callback=nws_callback(alert_fn))
        result = alerts.fetch_route_alerts([[(0.0, 41.0, -90.0), (25.0, 40.0, -90.0), (50.0, 39.0, -90.0)]])
        assert result.status == alerts.STATUS_OK
        assert [(a.alert.event, a.from_mile, a.to_mile) for a in result.by_route[0]] == [
            ("Blizzard Warning", 0.0, 25.0),
            ("Wind Advisory", 0.0, 50.0),
        ]

    def test_shared_points_are_fetched_once(self, mocked):
        mocked.add_callback(responses.GET, NWS_ALERTS_URL, callback=nws_callback())
        alerts.fetch_route_alerts([[(0.0, 41.0, -90.0)], [(0.0, 41.001, -90.001)]])
        assert len(mocked.calls) == 1

    def test_outside_coverage_is_not_an_error(self, mocked):
        mocked.add(responses.GET, NWS_ALERTS_URL, status=404, json={"title": "Not Found"})
        result = alerts.fetch_route_alerts([[(0.0, 49.5, -95.0)]])
        assert result.status == alerts.STATUS_OK
        assert result.by_route == ((),)

    def test_failures_are_reported_not_raised(self, mocked):
        mocked.add(responses.GET, NWS_ALERTS_URL, status=503)
        assert alerts.fetch_route_alerts([[(0.0, 41.0, -90.0)]]).status == alerts.STATUS_UNAVAILABLE

    def test_some_points_failing_is_partial(self, mocked):
        def flaky(request):
            lat = float(parse_qs(urlparse(request.url).query)["point"][0].split(",")[0])
            if lat > 40.5:
                return 503, {}, ""
            return 200, {"Content-Type": "application/json"}, json.dumps({"features": []})

        mocked.add_callback(responses.GET, NWS_ALERTS_URL, callback=flaky)
        result = alerts.fetch_route_alerts([[(0.0, 41.0, -90.0), (25.0, 40.0, -90.0)]])
        assert result.status == alerts.STATUS_PARTIAL

    def test_malformed_features_are_skipped(self, mocked):
        body = {"features": [{"properties": {"event": "No id"}}, "junk", nws_alert_feature()]}
        mocked.add(responses.GET, NWS_ALERTS_URL, json=body)
        result = alerts.fetch_route_alerts([[(0.0, 41.0, -90.0)]])
        assert [a.alert.event for a in result.by_route[0]] == ["High Wind Warning"]

    def test_disabled_makes_no_calls(self, mocked, settings):
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "ALERTS_ENABLED": False}
        result = alerts.fetch_route_alerts([[(0.0, 41.0, -90.0)]])
        assert result.status == alerts.STATUS_DISABLED
        assert len(mocked.calls) == 0


def _windy_until(storm_until: datetime):
    """Open-Meteo mock: 60 mph (No Travel) before ``storm_until``, calm after."""

    def _callback(request):
        query = parse_qs(urlparse(request.url).query)
        count = len(query["latitude"][0].split(","))
        hour = datetime.strptime(query["start_hour"][0], TIME_FORMAT).replace(tzinfo=timezone.utc)
        end = datetime.strptime(query["end_hour"][0], TIME_FORMAT).replace(tzinfo=timezone.utc)
        hours = []
        while hour <= end:
            hours.append(hour)
            hour += timedelta(hours=1)
        zeros = [0.0] * len(hours)
        hourly = {
            "time": [h.strftime(TIME_FORMAT) for h in hours],
            "wind_speed_10m": [60.0 if h < storm_until else 8.0 for h in hours],
            "rain": zeros, "showers": zeros, "snowfall": zeros,
        }
        bodies = [{"hourly": hourly} for _ in range(count)]
        return 200, {"Content-Type": "application/json"}, json.dumps(bodies if count > 1 else bodies[0])

    return _callback


class TestPlanResponse:
    def test_plan_includes_timing_roads_departures_and_alerts(self, client, mocked):
        register_happy_path(mocked, alert_fn=lambda lat, lon: [nws_alert_feature()])
        data = client.post(PLAN_URL, plan_payload(), format="json").json()["data"]
        assert data["alerts_status"] == "ok"
        assert data["timing_model"] == {"truck_max_speed_mph": 65.0, "rest_breaks": True,
                                        "routing_profile": "car (OSRM, truck speed cap only)"}
        assert [o["offset_hours"] for o in data["departure_options"]] == [0, 3, 6, 12, 24]
        assert "already the safest" in data["departure_advice"]
        route = data["routes"][0]
        assert route["alerts"][0]["event"] == "High Wind Warning"
        assert route["rest_stops"] == []
        checkpoint = route["checkpoints"][1]
        assert set(checkpoint) >= {"road", "speed_mph", "driving_hours", "elapsed_hours"}
        assert abs(checkpoint["weather"]["forecast_offset_minutes"]) <= 30

    def test_alert_outage_does_not_fail_the_plan(self, client, mocked):
        register_happy_path(mocked)
        mocked.replace(responses.GET, NWS_ALERTS_URL, status=503)
        res = client.post(PLAN_URL, plan_payload(), format="json")
        assert res.status_code == 200
        assert res.json()["data"]["alerts_status"] == "unavailable"

    def test_rest_breaks_flag_is_echoed(self, client, mocked):
        register_happy_path(mocked)
        data = client.post(PLAN_URL, plan_payload(rest_breaks=False), format="json").json()["data"]
        assert data["request"]["rest_breaks"] is False
        assert data["timing_model"]["rest_breaks"] is False

    def test_storm_now_suggests_later_departure(self, client, mocked):
        departure = future_departure()
        register_happy_path(mocked)
        mocked.remove(responses.GET, OPEN_METEO_URL)
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=_windy_until(departure + timedelta(hours=8)))
        data = client.post(
            PLAN_URL, plan_payload(departure_datetime=departure.isoformat()), format="json"
        ).json()["data"]
        assert data["recommended_route_id"] is None
        assert data["departure_advice"].startswith("Leaving 12 h later is safer")
        assert [o["offset_hours"] for o in data["departure_options"] if o["is_best"]] == [12]


@pytest.mark.parametrize("trip_hours, expected", [
    (0, 48), (11, 48), (48, 48), (48.2, 54), (69.3, 72), (119, 120), (300, 120),
])
def test_heatmap_hours_cover_the_trip_within_bounds(trip_hours, expected):
    from routing.services.planner import heatmap_hours
    assert heatmap_hours(trip_hours) == expected
