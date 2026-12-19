"""API tests for POST /api/routes/plan/ and GET /api/health/ (HTTP fully mocked)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest
import requests
import responses
from rest_framework.test import APIClient

from tests.conftest import (
    GUST_OFFSET_MPH,
    NOMINATIM_URL,
    OPEN_METEO_URL,
    OSRM_URL_PREFIX,
    ROUTE_EAST,
    ROUTE_FAR_EAST,
    ROUTE_WEST,
    future_departure,
    osrm_payload,
    register_happy_path,
    windy_west,
)

PLAN_URL = "/api/routes/plan/"


@pytest.fixture
def client():
    return APIClient()


def payload(**overrides):
    base = {
        "origin": "Chicago, IL",
        "destination": "St. Louis, MO",
        "departure_datetime": future_departure().isoformat(),
        "load_weight_lb": 35000,
        "sampling_interval_miles": 25,
    }
    return base | overrides


def _calls(rsps, prefix):
    return [c for c in rsps.calls if c.request.url.startswith(prefix)]


class TestHealth:
    def test_health(self, client):
        res = client.get("/api/health/")
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True and body["error"] is None
        assert body["data"]["status"] == "ok"
        assert re.match(r"^\d+\.\d+\.\d+$", body["data"]["version"])
        assert body["data"]["commit"]


class TestErrorEnvelope:
    def test_unknown_url_uses_envelope(self, client):
        res = client.get("/api/does-not-exist/")
        assert res.status_code == 404
        assert res.json() == {"success": False, "data": None,
                              "error": {"code": "not_found", "message": "Not found.", "details": {}}}

    def test_unknown_url_uses_envelope_in_debug(self, client, settings):
        settings.DEBUG = True
        res = client.get("/api/nope/")
        assert res.status_code == 404
        assert res["Content-Type"] == "application/json"

    def test_spoofed_forwarded_for_does_not_reset_throttle(self, client, settings):
        from rest_framework.throttling import AnonRateThrottle
        throttle = AnonRateThrottle()
        request_a = client.get("/api/health/", HTTP_X_FORWARDED_FOR="1.1.1.1").wsgi_request
        request_b = client.get("/api/health/", HTTP_X_FORWARDED_FOR="2.2.2.2").wsgi_request
        from rest_framework.request import Request
        assert throttle.get_ident(Request(request_a)) == throttle.get_ident(Request(request_b))


class TestPlanHappyPath:
    def test_envelope_and_structure(self, client, mocked):
        register_happy_path(mocked)
        res = client.post(PLAN_URL, payload(), format="json")
        assert res.status_code == 200, res.content
        body = res.json()
        assert body["success"] is True and body["error"] is None
        data = body["data"]
        assert data["request"]["origin"]["lat"] == pytest.approx(41.8781)
        assert data["request"]["sampling_interval_miles"] == 25
        assert [lvl["label"] for lvl in data["risk_levels"]] == [
            "Low", "Moderate", "High", "Severe", "No Travel",
        ]
        assert len(data["routes"]) == 3
        route = data["routes"][0]
        for key in (
            "route_id", "label", "rank", "is_recommended", "is_travelable", "summary", "distance_miles",
            "duration_seconds", "arrival_eta", "max_risk_level", "segment_miles", "geometry",
            "checkpoints", "heatmap",
        ):
            assert key in route
        checkpoint = route["checkpoints"][1]
        assert checkpoint["mile"] == 25.0
        assert set(checkpoint["weather"]) == {
            "wind_mph", "gust_mph", "rain_in_hr", "snow_in_hr", "forecast_time", "forecast_offset_minutes",
        }
        assert set(checkpoint["risk"]) == {"overall", "wind", "rain", "snow", "drivers"}
        assert route["geometry"][0] == [41.8781, -87.6298]
        assert "." not in checkpoint["eta"] and checkpoint["eta"].endswith("Z")

    def test_gusts_are_reported_but_do_not_change_risk(self, client, mocked):
        # Sustained 20 mph (Low) with 62 mph gusts: gusts are shown, risk stays Low.
        register_happy_path(mocked, wind_fn=lambda lat, lon: 20.0)
        body = client.post(PLAN_URL, payload(load_weight_lb=80000), format="json").json()
        for route in body["data"]["routes"]:
            assert route["max_risk_level"]["label"] == "Low"
            for checkpoint in route["checkpoints"]:
                assert checkpoint["weather"]["gust_mph"] == 20.0 + GUST_OFFSET_MPH
                assert checkpoint["risk"]["wind"]["label"] == "Low"

    def test_calm_weather_ranks_by_duration(self, client, mocked, settings):
        # Raise the truck speed cap so the mock durations decide (route 1 averages 73 mph).
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "TRUCK_MAX_SPEED_MPH": 80.0}
        register_happy_path(mocked)
        data = client.post(PLAN_URL, payload(), format="json").json()["data"]
        assert [r["route_id"] for r in data["routes"]] == [1, 0, 2]
        assert data["recommended_route_id"] == 1
        assert all(r["max_risk_level"]["label"] == "Low" for r in data["routes"])
        assert all(r["average_risk"] == 0.0 for r in data["routes"])
        assert data["advisory"] == (
            "Route B via I 74, I 55 is recommended: ties on Severe miles, High miles and average risk; "
            "shortest travel time (4.4 h vs 5.0 h on Route A)."
        )

    def test_heavy_load_in_high_wind_avoids_windy_route(self, client, mocked):
        register_happy_path(mocked, wind_fn=windy_west)
        data = client.post(PLAN_URL, payload(load_weight_lb=35000), format="json").json()["data"]
        best, runner_up, worst = data["routes"]
        assert best["route_id"] == 0 and best["is_recommended"] is True
        assert runner_up["route_id"] == 2 and runner_up["is_travelable"] is True
        assert worst["is_travelable"] is False
        assert worst["max_risk_level"]["label"] == "No Travel"
        assert worst["segment_miles"]["No Travel"] > 0
        assert best["label"] == "Route A"
        assert data["advisory"] == (
            "Route A via I 55 is recommended: ties on Severe miles, High miles and average risk; "
            "shortest travel time (5.0 h vs 5.6 h on Route C). Not eligible: Route B (No Travel miles)."
        )

    @pytest.mark.parametrize("load, expected", [(30000, "Severe"), (30000.5, "No Travel"), (30001, "No Travel")])
    def test_strict_load_cutoff_end_to_end(self, client, mocked, load, expected):
        register_happy_path(mocked, wind_fn=windy_west)
        data = client.post(PLAN_URL, payload(load_weight_lb=load), format="json").json()["data"]
        west = next(r for r in data["routes"] if r["route_id"] == 1)
        assert west["max_risk_level"]["label"] == expected
        assert west["is_travelable"] is (expected != "No Travel")

    def test_average_risk_and_reason_in_response(self, client, mocked):
        # Wind on route B (west) and on the southern half of route C (far east); route A stays calm.
        def windy_west_and_far_east(lat, lon):
            return 50.0 if lon > -88.0 and lat < 40.5 else windy_west(lat, lon)

        register_happy_path(mocked, wind_fn=windy_west_and_far_east)
        data = client.post(PLAN_URL, payload(load_weight_lb=30000), format="json").json()["data"]
        east, west, _far_east = sorted(data["routes"], key=lambda r: r["route_id"])
        assert east["average_risk"] == 0.0
        assert 0 < west["average_risk"] <= 4
        assert data["recommended_route_id"] == 0
        assert data["advisory"].startswith("Route A via I 55 is recommended: fewest Severe miles (0.0 mi vs ")
        assert re.search(r" on Route [BC]\)\.$", data["advisory"])

    def test_all_routes_no_travel(self, client, mocked):
        register_happy_path(mocked, snow=3.5)
        data = client.post(PLAN_URL, payload(), format="json").json()["data"]
        assert data["recommended_route_id"] is None
        assert all(not r["is_recommended"] for r in data["routes"])
        assert "no travel" in data["advisory"].lower()

    def test_checkpoint_spacing_follows_interval(self, client, mocked):
        register_happy_path(mocked)
        data = client.post(PLAN_URL, payload(sampling_interval_miles=50), format="json").json()["data"]
        miles = [c["mile"] for c in data["routes"][0]["checkpoints"]]
        assert miles[:3] == [0.0, 50.0, 100.0]

    def test_heatmap_covers_0_to_48_hours(self, client, mocked):
        register_happy_path(mocked)
        heatmap = client.post(PLAN_URL, payload(), format="json").json()["data"]["routes"][0]["heatmap"]
        assert heatmap["hour_offsets"] == list(range(49))
        assert len(heatmap["hours"]) == 49
        assert len(heatmap["risk"]) == len(heatmap["points"])
        assert all(len(row) == 49 for row in heatmap["risk"])

    def test_heatmap_reaches_the_arrival_of_a_long_trip(self, client, mocked):
        # About 300 mi at a 5 mph average: roughly 60 h of driving plus HOS rests.
        slow = [
            {"coords": ROUTE_EAST, "distance": 480_000, "duration": 216_000, "summary": "I 55"},
            {"coords": ROUTE_WEST, "distance": 450_000, "duration": 220_000, "summary": "I 74, I 55"},
            {"coords": ROUTE_FAR_EAST, "distance": 530_000, "duration": 230_000, "summary": "I 57, I 64"},
        ]
        register_happy_path(mocked, osrm=osrm_payload(slow))
        data = client.post(PLAN_URL, payload(), format="json").json()["data"]
        route = data["routes"][0]
        span = route["heatmap"]["hour_offsets"][-1]
        assert span > 48 and span % 6 == 0
        assert span >= route["duration_hours"]
        assert all(len(row) == span + 1 for row in route["heatmap"]["risk"])

    def test_lat_lon_input_skips_geocoding(self, client, mocked):
        register_happy_path(mocked)
        res = client.post(
            PLAN_URL, payload(origin="41.8781,-87.6298", destination="38.627, -90.1994"), format="json"
        )
        assert res.status_code == 200
        assert _calls(mocked, NOMINATIM_URL) == []

    def test_repeat_request_is_served_from_cache(self, client, mocked):
        register_happy_path(mocked)
        client.post(PLAN_URL, payload(), format="json")
        first = len(mocked.calls)
        client.post(PLAN_URL, payload(), format="json")
        assert len(mocked.calls) == first


class TestValidation:
    @pytest.mark.parametrize(
        "overrides, field",
        [
            ({"sampling_interval_miles": 15}, "sampling_interval_miles"),
            ({"load_weight_lb": -5}, "load_weight_lb"),
            ({"load_weight_lb": 90001}, "load_weight_lb"),
            ({"origin": ""}, "origin"),
            ({"destination": "   "}, "destination"),
            ({"departure_datetime": "not-a-date"}, "departure_datetime"),
        ],
    )
    def test_invalid_fields(self, client, overrides, field):
        res = client.post(PLAN_URL, payload(**overrides), format="json")
        assert res.status_code == 400
        body = res.json()
        assert body["success"] is False and body["data"] is None
        assert body["error"]["code"] == "validation_error"
        assert field in body["error"]["details"]

    def test_missing_fields(self, client):
        res = client.post(PLAN_URL, {}, format="json")
        details = res.json()["error"]["details"]
        assert res.status_code == 400
        assert {"origin", "destination", "departure_datetime", "load_weight_lb"} <= set(details)

    def test_departure_in_the_past(self, client):
        past = datetime.now(timezone.utc) - timedelta(hours=3)
        res = client.post(PLAN_URL, payload(departure_datetime=past.isoformat()), format="json")
        assert res.status_code == 400
        assert "departure_datetime" in res.json()["error"]["details"]

    def test_departure_too_far_ahead(self, client):
        far = datetime.now(timezone.utc) + timedelta(days=8)
        res = client.post(PLAN_URL, payload(departure_datetime=far.isoformat()), format="json")
        assert res.status_code == 400

    def test_naive_departure_is_treated_as_utc(self, client, mocked):
        register_happy_path(mocked)
        naive = future_departure().replace(tzinfo=None).isoformat()
        res = client.post(PLAN_URL, payload(departure_datetime=naive), format="json")
        assert res.status_code == 200
        assert res.json()["data"]["request"]["departure_datetime"].endswith(("Z", "+00:00"))

    def test_same_origin_and_destination(self, client):
        res = client.post(PLAN_URL, payload(destination="chicago, il "), format="json")
        assert res.status_code == 400
        assert "non_field_errors" in res.json()["error"]["details"]

    @pytest.mark.parametrize(
        "origin, destination",
        [
            ("40,-100", "40.0,-100"),
            ("40.000001, -100", "40,-100.000000"),
            (" 41.8781,-87.6298 ", "41.87810, -87.62980"),
        ],
    )
    def test_equivalent_coordinates_are_the_same_place(self, client, origin, destination):
        res = client.post(PLAN_URL, payload(origin=origin, destination=destination), format="json")
        assert res.status_code == 400
        assert "non_field_errors" in res.json()["error"]["details"]

    def test_distinct_coordinates_are_accepted(self, client, mocked):
        register_happy_path(mocked)
        res = client.post(
            PLAN_URL, payload(origin="41.8781,-87.6298", destination="41.8782,-87.6298"), format="json"
        )
        assert res.status_code != 400

    def test_get_not_allowed(self, client):
        res = client.get(PLAN_URL)
        assert res.status_code == 405
        assert res.json()["success"] is False


class TestUpstreamFailures:
    def test_unknown_location(self, client, mocked):
        mocked.add(responses.GET, NOMINATIM_URL, json=[])
        res = client.post(PLAN_URL, payload(origin="Nowhereville XYZ"), format="json")
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "location_not_found"

    def test_unknown_origin_names_the_origin_field(self, client, mocked):
        mocked.add(responses.GET, NOMINATIM_URL, json=[])
        res = client.post(PLAN_URL, payload(origin="Nowhereville XYZ"), format="json")
        error = res.json()["error"]
        assert res.status_code == 422
        assert error["code"] == "location_not_found"
        assert error["details"]["query"] == "Nowhereville XYZ"
        assert error["details"]["origin"] == [error["message"]]
        assert "destination" not in error["details"]

    def test_unknown_destination_names_the_destination_field(self, client, mocked):
        def nominatim(request):
            found = "chicago" in request.url.lower()
            body = [{"display_name": "Chicago, IL", "lat": "41.88", "lon": "-87.63"}] if found else []
            return 200, {}, json.dumps(body)

        mocked.add_callback(responses.GET, NOMINATIM_URL, callback=nominatim)
        res = client.post(PLAN_URL, payload(destination="Atlantis QQ"), format="json")
        error = res.json()["error"]
        assert res.status_code == 422
        assert error["code"] == "location_not_found"
        assert error["details"]["query"] == "Atlantis QQ"
        assert error["details"]["destination"] == [error["message"]]
        assert "origin" not in error["details"]

    def test_unknown_location_is_not_logged_as_text(self, client, mocked, caplog):
        mocked.add(responses.GET, NOMINATIM_URL, json=[])
        with caplog.at_level("DEBUG"):
            res = client.post(PLAN_URL, payload(origin="Secret Farm Road 42"), format="json")
        assert res.status_code == 422
        # The response may echo the input back to its sender; logs must not keep it.
        assert "Secret Farm Road 42" in res.json()["error"]["message"]
        logged = caplog.text.lower()
        assert "secret farm road" not in logged
        assert "location_not_found" in logged
        assert "query_sha256" in logged

    def test_connection_error_log_omits_query_string(self, client, mocked, caplog):
        mocked.add(
            responses.GET,
            NOMINATIM_URL,
            body=requests.exceptions.ConnectionError("Max retries exceeded with url: /search?q=secret+farm+road"),
        )
        with caplog.at_level("DEBUG"):
            res = client.post(PLAN_URL, payload(origin="Secret Farm Road"), format="json")
        assert res.status_code == 502
        assert "secret" not in caplog.text.lower()
        assert "ConnectionError" in caplog.text

    def test_osrm_timeout(self, client, mocked):
        register_happy_path(mocked)
        mocked.replace(
            responses.GET,
            re.compile(OSRM_URL_PREFIX.replace(".", r"\.") + ".*"),
            body=requests.exceptions.ReadTimeout("slow"),
        )
        res = client.post(PLAN_URL, payload(), format="json")
        assert res.status_code == 504
        assert res.json()["error"]["code"] == "upstream_timeout"

    def test_single_corridor_is_422_without_weather_calls(self, client, mocked):
        one = [{"coords": ROUTE_EAST, "distance": 480_000, "duration": 18_000, "summary": "I 55"}]
        register_happy_path(mocked, osrm=osrm_payload(one))
        res = client.post(PLAN_URL, payload(), format="json")
        assert res.status_code == 422
        error = res.json()["error"]
        assert error["code"] == "insufficient_distinct_routes"
        assert error["details"] == {"required_routes": 3, "found_routes": 1}
        hosts = {re.sub(r"\?.*", "", call.request.url) for call in mocked.calls}
        assert OPEN_METEO_URL not in hosts
        assert not any("weather.gov" in url for url in hosts)

    def test_no_route(self, client, mocked):
        register_happy_path(mocked, osrm={"code": "NoRoute", "routes": []})
        res = client.post(PLAN_URL, payload(), format="json")
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "no_route_found"

    def test_weather_service_error(self, client, mocked):
        register_happy_path(mocked)
        mocked.replace(responses.GET, OPEN_METEO_URL, status=500, json={"error": True})
        res = client.post(PLAN_URL, payload(), format="json")
        assert res.status_code == 502
        body = res.json()
        assert body["error"]["code"] == "upstream_unavailable"
        assert "weather" in body["error"]["message"].lower()
