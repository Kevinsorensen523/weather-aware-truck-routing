"""Truck routing through openrouteservice (driving-hgv) when ORS_API_KEY is set."""
from __future__ import annotations

import json
import re

import pytest
import responses
from rest_framework.test import APIClient

from routing.exceptions import NoRouteFound, UpstreamUnavailable
from routing.services import ors, route_search
from routing.services.geocoding import Location
from tests.conftest import future_departure, register_happy_path

ORS_URL = "https://api.openrouteservice.org/v2/directions/driving-hgv/geojson"
OSRM_RE = re.compile(r"https://router\.project-osrm\.org/.*")
ORIGIN = Location("origin", 39.0, -100.0)
DESTINATION = Location("destination", 39.0, -96.0)
NORTH = [[-100.0, 39.0], [-98.0, 39.6], [-96.0, 39.0]]
SOUTH = [[-100.0, 39.0], [-98.0, 38.4], [-96.0, 39.0]]
STRAIGHT = [[-100.0, 39.0], [-96.0, 39.0]]


@pytest.fixture
def ors_key(settings):
    settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "ORS_API_KEY": "test-key"}


def feature(coords, duration=10_000.0, distance=320_000.0, steps=None):
    steps = steps if steps is not None else [
        {"distance": 1_000.0, "duration": 60.0, "name": "-"},
        {"distance": distance - 1_000.0, "duration": duration - 60.0, "name": "I 70"},
    ]
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"summary": {"distance": distance, "duration": duration},
                           "segments": [{"distance": distance, "duration": duration, "steps": steps}]}}


def body(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def not_found(code):
    return {"error": {"code": code, "message": "Route could not be found between locations."}}


class TestRestrictions:
    def test_a_loaded_53_ft_semi_with_gross_weight_in_tonnes(self):
        limits = ors.restrictions(load_weight_lb=45_000, hazmat=False)
        assert limits["height"] == pytest.approx(4.11)
        assert limits["width"] == pytest.approx(2.59)
        assert limits["length"] == pytest.approx(21.95)
        assert limits["weight"] == pytest.approx((45_000 + ors.TRUCK_TARE_LB) / ors.LB_PER_TONNE, abs=0.01)
        assert limits["hazmat"] is False

    def test_hazmat_is_passed_through(self):
        assert ors.restrictions(load_weight_lb=0, hazmat=True)["hazmat"] is True


class TestFetch:
    def test_posts_the_truck_profile_and_parses_the_route(self, mocked, ors_key):
        mocked.add(responses.POST, ORS_URL, json=body(feature(NORTH)))
        (route,) = ors.fetch_routes(ORIGIN, DESTINATION, ors.restrictions(30_000, False))
        request = mocked.calls[0].request
        sent = json.loads(request.body)
        assert request.headers["Authorization"] == "test-key"
        assert sent["coordinates"] == [[-100.0, 39.0], [-96.0, 39.0]]
        assert sent["options"]["vehicle_type"] == "hgv"
        assert sent["options"]["profile_params"]["restrictions"]["hazmat"] is False
        assert route.route_id == 0
        assert route.coordinates[1] == (39.6, -98.0)
        assert route.distance_miles == pytest.approx(198.84, abs=0.01)
        assert route.duration_seconds == 10_000.0
        assert [road.road for road in route.roads] == ["I 70"]
        assert len(route.step_times) == 2

    @pytest.mark.parametrize("code", [2009, 2010])
    def test_unroutable_trip_is_no_route_found(self, mocked, ors_key, code):
        mocked.add(responses.POST, ORS_URL, status=404, json=not_found(code))
        with pytest.raises(NoRouteFound):
            ors.fetch_routes(ORIGIN, DESTINATION, ors.restrictions(0, False))

    def test_rejected_key_is_an_upstream_error(self, mocked, ors_key):
        mocked.add(responses.POST, ORS_URL, status=403, json={"error": "Access to this API has been disallowed"})
        with pytest.raises(UpstreamUnavailable):
            ors.fetch_routes(ORIGIN, DESTINATION, ors.restrictions(0, False))

    def test_via_point_is_limited_to_the_snap_radius(self, mocked, ors_key):
        mocked.add(responses.POST, ORS_URL, json=body(feature(SOUTH)))
        found = ors.fetch_route_via(ORIGIN, (38.4, -98.0), DESTINATION, 4, ors.restrictions(0, False))
        sent = json.loads(mocked.calls[0].request.body)
        assert sent["coordinates"][1] == [-98.0, 38.4]
        assert sent["radiuses"] == [-1, pytest.approx(route_search.MAX_VIA_SNAP_MILES * 1609.344), -1]
        assert found.option.route_id == 4 and found.via_snap_miles == 0.0

    def test_unroutable_via_point_is_skipped(self, mocked, ors_key):
        mocked.add(responses.POST, ORS_URL, status=404, json=not_found(2010))
        assert ors.fetch_route_via(ORIGIN, (38.4, -98.0), DESTINATION, 4, ors.restrictions(0, False)) is None

    def test_identical_requests_are_cached(self, mocked, ors_key):
        mocked.add(responses.POST, ORS_URL, json=body(feature(NORTH)))
        limits = ors.restrictions(0, False)
        assert ors.fetch_routes(ORIGIN, DESTINATION, limits) == ors.fetch_routes(ORIGIN, DESTINATION, limits)
        assert len(mocked.calls) == 1


class TestProvider:
    def test_three_route_search_uses_trucks_when_a_key_is_set(self, mocked, ors_key):
        replies = iter([body(feature(STRAIGHT)), body(feature(NORTH, 12_000)), body(feature(SOUTH, 13_000))])
        mocked.add_callback(responses.POST, ORS_URL, callback=lambda request: (200, {}, json.dumps(next(replies))))
        mocked.add(responses.GET, OSRM_RE, status=500)
        routes = route_search.find_three_routes(ORIGIN, DESTINATION, truck=ors.restrictions(30_000, False))
        assert len(routes) == 3
        assert all("openrouteservice" in call.request.url for call in mocked.calls)

    def test_without_a_key_the_car_profile_is_used(self, mocked):
        assert route_search.routing_profile() == "car (OSRM, truck speed cap only)"


class TestPlanApi:
    def test_hazmat_and_the_routing_profile_are_reported(self, mocked):
        register_happy_path(mocked)
        res = APIClient().post("/api/routes/plan/", {
            "origin": "Chicago, IL", "destination": "St. Louis, MO", "load_weight_lb": 20_000,
            "departure_datetime": future_departure().isoformat(), "hazmat": True,
        }, format="json")
        assert res.status_code == 200, res.content
        data = res.json()["data"]
        assert data["request"]["hazmat"] is True
        assert data["timing_model"]["routing_profile"] == "car (OSRM, truck speed cap only)"
