"""Wait-vs-detour advice, long-detour flags and driver-chosen rest stops."""
from __future__ import annotations

import pytest

from routing.services import wait_advice
from routing.services.risk_engine import RouteRiskInput, rank_routes
from routing.services.trip_timeline import (
    BREAK_SECONDS,
    REST_SECONDS,
    STOP_BREAK,
    STOP_REST,
    DriveSegment,
    build_timeline,
)

HOUR = 3600.0
CALM = {"Low": 100.0}
STORMY = {"Low": 70.0, "No Travel": 30.0}
SEVERE_30 = {"Low": 70.0, "Severe": 30.0}


def inputs(*routes):
    return [RouteRiskInput(route_id=i, duration_seconds=d * HOUR, segment_miles=m) for i, (d, m) in enumerate(routes)]


class TestPlannedRests:
    def test_rest_is_taken_at_the_chosen_mile(self):
        # 60 mph for 300 mi; the driver rests at mile 120.
        timeline = build_timeline([DriveSegment(0, 300, 5 * HOUR)], planned_rest_miles=(120,))
        assert [(s.kind, round(s.mile), s.planned) for s in timeline.stops] == [(STOP_REST, 120, True)]
        assert timeline.stops[0].starts_after_seconds == pytest.approx(2 * HOUR)
        assert timeline.total_seconds == pytest.approx(5 * HOUR + REST_SECONDS)
        # A checkpoint after the rest is reached 10 h later than without it.
        assert timeline.elapsed_at(180) == pytest.approx(3 * HOUR + REST_SECONDS)

    def test_a_chosen_rest_resets_the_hours_of_service_clocks(self):
        # 900 mi at 60 mph. Resting at mile 300 (5 h) means the next 8 h break is at mile 780
        # and no automatic 10-h rest is needed.
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)], planned_rest_miles=(300,))
        assert [(s.kind, round(s.mile), s.planned) for s in timeline.stops] == [
            (STOP_REST, 300, True), (STOP_BREAK, 780, False),
        ]
        assert timeline.total_seconds == pytest.approx(15 * HOUR + REST_SECONDS + BREAK_SECONDS)

    def test_automatic_stops_still_apply_before_a_late_choice(self):
        # Resting at mile 800 is past the 11-h limit (mile 660): the legal rest comes first.
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)], planned_rest_miles=(800,))
        kinds = [(s.kind, round(s.mile), s.planned) for s in timeline.stops]
        assert kinds[:2] == [(STOP_BREAK, 480, False), (STOP_REST, 660, False)]
        assert (STOP_REST, 800, True) in kinds

    def test_choices_outside_the_route_are_ignored(self):
        timeline = build_timeline([DriveSegment(0, 300, 5 * HOUR)], planned_rest_miles=(0, 300, 450))
        assert timeline.stops == ()

    def test_chosen_rests_apply_even_without_automatic_stops(self):
        timeline = build_timeline([DriveSegment(0, 300, 5 * HOUR)], rest_breaks=False, planned_rest_miles=(60,))
        assert [(s.kind, round(s.mile)) for s in timeline.stops] == [(STOP_REST, 60)]

    def test_a_chosen_rest_at_the_break_mile_replaces_the_break(self):
        # The 8-h break would fall at mile 480; resting 10 h there covers it.
        timeline = build_timeline([DriveSegment(0, 900, 15 * HOUR)], planned_rest_miles=(480,))
        assert [(s.kind, round(s.mile), s.planned) for s in timeline.stops] == [(STOP_REST, 480, True)]

    def test_rests_are_taken_in_route_order(self):
        timeline = build_timeline([DriveSegment(0, 300, 5 * HOUR)], planned_rest_miles=(240, 60))
        assert [round(s.mile) for s in timeline.stops] == [60, 240]
        assert timeline.total_seconds == pytest.approx(5 * HOUR + 2 * REST_SECONDS)


class TestWaitOption:
    def test_suggests_waiting_for_a_faster_route_when_the_detour_is_long(self):
        # A (8 h) is blocked for the first 3 h; C (22 h) is clear now and is recommended.
        def at(hours):
            return inputs((8, STORMY if hours < 3 else CALM), (10, STORMY if hours < 6 else CALM), (22, CALM))

        option = wait_advice.find_wait_option(rank_routes(at(0)), at)
        assert option is not None
        assert (option.route.route_id, option.wait_hours) == (0, 3)
        assert option.arrival_seconds == pytest.approx(11 * HOUR)
        assert option.saved_seconds == pytest.approx(11 * HOUR)
        assert option.recommended.route_id == 2

    def test_no_suggestion_when_waiting_is_not_at_least_an_hour_faster(self):
        def at(hours):
            return inputs((8, STORMY if hours < 3 else CALM), (11.5, CALM), (12, CALM))

        assert wait_advice.find_wait_option(rank_routes(at(0)), at) is None

    def test_the_faster_route_must_not_be_riskier_than_the_recommended_one(self):
        # After the wait, A still has Severe miles while C has none.
        def at(hours):
            return inputs((8, STORMY if hours < 3 else SEVERE_30), (30, STORMY), (22, CALM))

        assert wait_advice.find_wait_option(rank_routes(at(0)), at) is None

    def test_picks_the_earliest_arrival(self):
        # A clears after 6 h (arrives 14 h); B clears after 1 h (arrives 11 h).
        def at(hours):
            return inputs((8, STORMY if hours < 6 else CALM), (10, STORMY if hours < 1 else CALM), (22, CALM))

        option = wait_advice.find_wait_option(rank_routes(at(0)), at)
        assert (option.route.route_id, option.wait_hours) == (1, 1)

    def test_no_suggestion_without_a_recommended_route(self):
        def at(hours):
            return inputs((8, STORMY), (10, STORMY), (22, STORMY))

        assert wait_advice.find_wait_option(rank_routes(at(0)), at) is None

    def test_message_names_route_wait_and_time_saved(self):
        def at(hours):
            return inputs((8, STORMY if hours < 3 else CALM), (10, STORMY), (22, CALM))

        option = wait_advice.find_wait_option(rank_routes(at(0)), at)
        text = wait_advice.wait_message(option, lambda route_id: "Route " + "ABC"[route_id])
        assert text == (
            "Route A arrives about 11 h sooner than Route C if you wait about 3 h before leaving, "
            "with no more weather risk."
        )


class TestDetour:
    def test_extra_time_against_the_fastest_route(self):
        assert wait_advice.extra_seconds(22 * HOUR, [8 * HOUR, 10 * HOUR, 22 * HOUR]) == pytest.approx(14 * HOUR)

    def test_long_detour_is_more_than_a_quarter_longer(self):
        durations = [8 * HOUR, 10 * HOUR, 10.1 * HOUR]
        assert not wait_advice.is_long_detour(10 * HOUR, durations)
        assert wait_advice.is_long_detour(10.1 * HOUR, durations)
        assert not wait_advice.is_long_detour(8 * HOUR, durations)


# --- API ---------------------------------------------------------------------

import json  # noqa: E402
from urllib.parse import parse_qs, urlparse  # noqa: E402

from rest_framework.test import APIClient  # noqa: E402

from tests.conftest import (  # noqa: E402
    ROUTE_EAST,
    ROUTE_FAR_EAST,
    ROUTE_WEST,
    WINDY_LON_THRESHOLD,
    _hours as hours_between,
    future_departure,
    osrm_payload,
    register_happy_path,
)

PLAN_URL = "/api/routes/plan/"
STORM_HOURS = 8  # the west route is windy for the first hours of the forecast window


@pytest.fixture
def client():
    return APIClient()


def plan_payload(**overrides):
    body = {
        "origin": "Chicago, IL",
        "destination": "St. Louis, MO",
        "departure_datetime": future_departure().isoformat(),
        "load_weight_lb": 35000,
        "sampling_interval_miles": 25,
    }
    return {**body, **overrides}


def passing_storm(request):
    """50 mph on the west route for the first STORM_HOURS forecast hours, calm after."""
    query = parse_qs(urlparse(request.url).query)
    lats = [float(v) for v in query["latitude"][0].split(",")]
    lons = [float(v) for v in query["longitude"][0].split(",")]
    times = hours_between(query["start_hour"][0], query["end_hour"][0])
    bodies = [
        {
            "latitude": lat, "longitude": lon,
            "hourly": {
                "time": times,
                "wind_speed_10m": [50.0 if lon < WINDY_LON_THRESHOLD and i < STORM_HOURS else 8.0
                                   for i in range(len(times))],
                "rain": [0.0] * len(times), "showers": [0.0] * len(times), "snowfall": [0.0] * len(times),
            },
        }
        for lat, lon in zip(lats, lons)
    ]
    return 200, {"Content-Type": "application/json"}, json.dumps(bodies if len(bodies) > 1 else bodies[0])


# West takes about 7 h. East and far east need just over 11 h of driving, so they add a
# 10-h rest: slow detours, still within the search's 1.6x duration cap.
DETOUR_OSRM = osrm_payload([
    {"coords": ROUTE_EAST, "distance": 500_000, "duration": 40_000, "summary": "I 55"},
    {"coords": ROUTE_WEST, "distance": 450_000, "duration": 25_000, "summary": "I 74, I 55"},
    {"coords": ROUTE_FAR_EAST, "distance": 520_000, "duration": 40_000, "summary": "I 57, I 64"},
])


class TestPlanApi:
    def test_calm_weather_has_no_wait_option_and_reports_detours(self, client, mocked):
        register_happy_path(mocked)
        data = client.post(PLAN_URL, plan_payload(), format="json").json()["data"]
        assert data["wait_option"] is None
        for route in data["routes"]:
            assert route["extra_hours_vs_fastest"] >= 0
            assert isinstance(route["is_long_detour"], bool)
        assert min(r["extra_hours_vs_fastest"] for r in data["routes"]) == 0
        for option in data["departure_options"]:
            assert option["arrival_eta"] > option["departure_datetime"]

    def test_warns_when_waiting_for_the_short_route_is_faster(self, client, mocked):
        register_happy_path(mocked, osrm=DETOUR_OSRM, weather=passing_storm)
        data = client.post(PLAN_URL, plan_payload(), format="json").json()["data"]
        by_id = {r["route_id"]: r for r in data["routes"]}
        recommended = by_id[data["recommended_route_id"]]
        wait = data["wait_option"]
        assert wait is not None, data["advisory"]
        assert wait["route_id"] != recommended["route_id"]
        assert 1 <= wait["wait_hours"] <= STORM_HOURS + 1
        assert wait["saves_hours"] >= 1
        assert wait["arrival_eta"] < recommended["arrival_eta"]
        assert wait["departure_datetime"] > data["request"]["departure_datetime"]
        assert wait["message"].startswith(wait["label"] + " arrives about ")
        assert recommended["is_recommended"]  # the recommendation itself is unchanged

    def test_driver_chosen_rest_moves_the_etas(self, client, mocked):
        register_happy_path(mocked)
        first = client.post(PLAN_URL, plan_payload(), format="json").json()["data"]
        route = first["routes"][0]
        mile = route["checkpoints"][2]["mile"]
        body = plan_payload(rest_plan={"route_id": route["route_id"], "rest_miles": [mile]})
        data = client.post(PLAN_URL, body, format="json").json()["data"]
        assert data["request"]["rest_plan"] == {"route_id": route["route_id"], "rest_miles": [mile]}
        replanned = next(r for r in data["routes"] if r["route_id"] == route["route_id"])
        planned = [s for s in replanned["rest_stops"] if s["planned"]]
        assert [(s["kind"], s["mile"]) for s in planned] == [("rest", mile)]
        assert replanned["duration_hours"] == pytest.approx(route["duration_hours"] + 10, abs=0.01)
        assert planned[0]["ends"] > planned[0]["starts"]
        others = [r for r in data["routes"] if r["route_id"] != route["route_id"]]
        assert all(not s["planned"] for r in others for s in r["rest_stops"])

    @pytest.mark.parametrize("rest_plan", [
        {"route_id": 3, "rest_miles": [10]},
        {"route_id": 0, "rest_miles": [-5]},
        {"route_id": 0, "rest_miles": []},
        {"route_id": 0, "rest_miles": [10, 20, 30, 40, 50]},
        {"rest_miles": [10]},
    ])
    def test_rejects_an_invalid_rest_plan(self, client, rest_plan):
        res = client.post(PLAN_URL, plan_payload(rest_plan=rest_plan), format="json")
        assert res.status_code == 400
        assert "rest_plan" in res.json()["error"]["details"]

    def test_rest_plan_may_be_null(self, client, mocked):
        register_happy_path(mocked)
        res = client.post(PLAN_URL, plan_payload(rest_plan=None), format="json")
        assert res.status_code == 200
        assert res.json()["data"]["request"]["rest_plan"] is None
