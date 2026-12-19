"""Exactly three distinct routes: geometry checks and the bounded via-point search."""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

import pytest
import requests
import responses

from routing.exceptions import InsufficientDistinctRoutes, UpstreamUnavailable
from routing.services import route_search
from routing.services.geocoding import Location
from routing.services.osrm import RouteOption

OSRM_RE = re.compile(r"https://router\.project-osrm\.org/route/v1/driving/.*")
ORIGIN = Location("origin", 39.0, -100.0)
DESTINATION = Location("destination", 39.0, -96.0)

# lon/lat pairs, as OSRM sends them. About 215 mi east-west across Kansas.
STRAIGHT = [[-100.0, 39.0], [-96.0, 39.0]]
NORTH = [[-100.0, 39.0], [-98.0, 39.6], [-96.0, 39.0]]
SOUTH = [[-100.0, 39.0], [-98.0, 38.4], [-96.0, 39.0]]
STRAIGHT_DENSE = [[-100.0 + i * 0.05, 39.0] for i in range(81)]


def option(coords, route_id=0, duration=10_000.0) -> RouteOption:
    return RouteOption(
        route_id=route_id, distance_miles=200.0, duration_seconds=duration, summary="",
        coordinates=tuple((lat, lon) for lon, lat in coords),
    )


def bump(width_deg: float, height_deg: float = 0.1):
    """STRAIGHT with its middle ``width_deg`` of longitude shifted north by ``height_deg``."""
    west, east = -98.0 - width_deg / 2, -98.0 + width_deg / 2
    top = 39.0 + height_deg
    return [[-100.0, 39.0], [west, 39.0], [west, top], [east, top], [east, 39.0], [-96.0, 39.0]]


def osrm_route(coords, duration=10_000.0, via_snap_m=0.0):
    return {
        "distance": 320_000, "duration": duration,
        "geometry": {"type": "LineString", "coordinates": coords},
        "legs": [{"summary": ""}],
    }, via_snap_m


def osrm_body(*routes):
    return {
        "code": "Ok",
        "routes": [r for r, _ in routes],
        "waypoints": [{"distance": 0.0}, {"distance": routes[0][1]}, {"distance": 0.0}],
    }


class FakeOsrm:
    """Serves the alternatives request, then one queued body per via-point request."""

    def __init__(self, mocked, alternatives, vias=()):
        self.alternatives = alternatives
        self.vias = list(vias)
        self.via_calls = 0
        self.alternative_calls = 0
        mocked.add_callback(responses.GET, OSRM_RE, callback=self)

    def __call__(self, request):
        points = urlsplit(request.url).path.rsplit("/", 1)[-1].count(";") + 1
        if points == 2:
            self.alternative_calls += 1
            return 200, {}, json.dumps(self.alternatives)
        self.via_calls += 1
        body = self.vias.pop(0) if self.vias else osrm_body(osrm_route(STRAIGHT))
        if isinstance(body, Exception):
            raise body
        status = 400 if body.get("code") != "Ok" else 200
        return status, {}, json.dumps(body)


class TestDistinctFraction:
    def test_identical_routes_with_different_vertex_spacing_are_duplicates(self):
        assert route_search.distinct_fraction(option(STRAIGHT), option(STRAIGHT_DENSE)) == pytest.approx(0, abs=0.01)
        assert not route_search.are_distinct(option(STRAIGHT), option(STRAIGHT_DENSE))

    def test_direction_does_not_matter(self):
        reverse = list(reversed(NORTH))
        assert route_search.distinct_fraction(option(STRAIGHT), option(reverse)) == pytest.approx(
            route_search.distinct_fraction(option(STRAIGHT), option(NORTH)), abs=0.01
        )

    def test_routes_sharing_only_start_and_end_are_distinct(self):
        assert route_search.distinct_fraction(option(NORTH), option(SOUTH)) > 0.9
        assert route_search.are_distinct(option(NORTH), option(SOUTH))

    def test_small_bump_is_below_the_20_percent_threshold(self):
        # About 18% of the bumped route and 13% of the straight one differ.
        assert route_search.MIN_DISTINCT_FRACTION == 0.20
        assert not route_search.are_distinct(option(STRAIGHT), option(bump(0.5)))

    def test_a_22_percent_detour_now_counts_as_distinct(self):
        # About 27% of the bumped route and 22% of the straight one differ.
        assert route_search.are_distinct(option(STRAIGHT), option(bump(0.9)))

    def test_wider_bump_is_above_the_threshold_for_both_routes(self):
        # About 34% of the bumped route and 30% of the straight one differ.
        straight, bumped = option(STRAIGHT), option(bump(1.2))
        assert route_search.distinct_fraction(straight, bumped) > 0.25
        assert route_search.distinct_fraction(bumped, straight) > 0.25
        assert route_search.are_distinct(straight, bumped)

    def test_shift_within_the_tolerance_counts_as_the_same_road(self):
        # 0.005 deg is about 0.35 mi: the other carriageway of a divided highway.
        assert not route_search.are_distinct(option(STRAIGHT), option(bump(2.0, height_deg=0.005)))


class TestCandidateChecks:
    def test_duration_cap_is_inclusive_at_160_percent(self):
        fastest = option(STRAIGHT, duration=10_000)
        assert route_search.is_acceptable(option(NORTH, duration=16_000), fastest)
        assert not route_search.is_acceptable(option(NORTH, duration=16_100), fastest)

    def test_out_and_back_loop_is_rejected(self):
        spur = [[-100.0, 39.0], [-98.0, 39.6], [-98.0, 39.9], [-98.0, 39.6], [-96.0, 39.0]]
        assert route_search.has_loop(option(spur))
        assert not route_search.has_loop(option(NORTH))
        assert not route_search.is_acceptable(option(spur), option(STRAIGHT))

    def test_displaced_endpoint_is_rejected(self):
        moved = [[-100.0, 39.1], [-98.0, 39.6], [-96.0, 39.0]]
        assert not route_search.is_acceptable(option(moved), option(STRAIGHT))


class TestSelection:
    def test_combinations_find_a_triple_that_greedy_would_miss(self):
        # Greedy keeps 0 and 1, then 2 and 3 both clash with 1; {0, 2, 3} is valid.
        clashes = {frozenset({1, 2}), frozenset({1, 3})}
        chosen = route_search.select_compatible([0, 1, 2, 3], 3, lambda a, b: frozenset({a, b}) not in clashes)
        assert chosen == (0, 2, 3)

    def test_returns_none_when_no_triple_exists(self):
        assert route_search.select_compatible([0, 1, 2], 3, lambda a, b: {a, b} != {1, 2}) is None


class TestFindThreeRoutes:
    def test_three_distinct_alternatives_need_no_via_search(self, mocked):
        fake = FakeOsrm(mocked, osrm_body(osrm_route(STRAIGHT), osrm_route(NORTH, 12_000), osrm_route(SOUTH, 13_000)))
        routes = route_search.find_three_routes(ORIGIN, DESTINATION)
        assert [r.route_id for r in routes] == [0, 1, 2]
        assert fake.via_calls == 0

    def test_via_point_fills_in_a_duplicate_alternative(self, mocked):
        fake = FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(STRAIGHT_DENSE, 10_500), osrm_route(NORTH, 12_000)),
            vias=[osrm_body(osrm_route(SOUTH, 13_000))],
        )
        routes = route_search.find_three_routes(ORIGIN, DESTINATION)
        assert len(routes) == 3 and fake.via_calls == 1
        assert [r.route_id for r in routes] == [0, 1, 2]
        assert routes[2].coordinates[1] == (38.4, -98.0)

    def test_three_from_four_candidates_skips_the_duplicate(self, mocked):
        FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(STRAIGHT_DENSE, 10_200)),
            vias=[osrm_body(osrm_route(NORTH, 12_000)), osrm_body(osrm_route(SOUTH, 13_000))],
        )
        routes = route_search.find_three_routes(ORIGIN, DESTINATION)
        assert [r.coordinates[1] for r in routes][1:] == [(39.6, -98.0), (38.4, -98.0)]

    def test_too_slow_via_route_is_not_used(self, mocked):
        FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(NORTH, 12_000)),
            vias=[osrm_body(osrm_route(SOUTH, 16_100))] + [osrm_body(osrm_route(STRAIGHT))] * 20,
        )
        with pytest.raises(InsufficientDistinctRoutes) as caught:
            route_search.find_three_routes(ORIGIN, DESTINATION)
        assert caught.value.details == {"required_routes": 3, "found_routes": 2}

    def test_far_snapped_via_point_is_rejected(self, mocked):
        far = route_search.MAX_VIA_SNAP_MILES * 1609.344 + 1
        FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(NORTH, 12_000)),
            vias=[osrm_body(osrm_route(SOUTH, 13_000, via_snap_m=far))],
        )
        with pytest.raises(InsufficientDistinctRoutes):
            route_search.find_three_routes(ORIGIN, DESTINATION)

    def test_unroutable_via_point_is_skipped(self, mocked):
        fake = FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(NORTH, 12_000)),
            vias=[{"code": "NoRoute"}, osrm_body(osrm_route(SOUTH, 13_000))],
        )
        assert len(route_search.find_three_routes(ORIGIN, DESTINATION)) == 3
        assert fake.via_calls == 2

    def test_exhausted_search_reports_how_many_were_found(self, mocked):
        fake = FakeOsrm(mocked, osrm_body(osrm_route(STRAIGHT)))
        with pytest.raises(InsufficientDistinctRoutes) as caught:
            route_search.find_three_routes(ORIGIN, DESTINATION)
        assert caught.value.status_code == 422
        assert caught.value.code == "insufficient_distinct_routes"
        assert caught.value.details == {"required_routes": 3, "found_routes": 1}
        assert fake.via_calls == route_search.MAX_VIA_REQUESTS

    def test_time_budget_stops_the_search_early(self, mocked):
        fake = FakeOsrm(mocked, osrm_body(osrm_route(STRAIGHT)))
        ticks = iter(range(0, 1000, 10))
        with pytest.raises(InsufficientDistinctRoutes):
            route_search.find_three_routes(ORIGIN, DESTINATION, clock=lambda: next(ticks))
        assert 0 < fake.via_calls < route_search.MAX_VIA_REQUESTS

    def test_upstream_outage_during_via_search_is_reported(self, mocked):
        FakeOsrm(
            mocked, osrm_body(osrm_route(STRAIGHT)),
            vias=[requests.exceptions.ConnectionError("down")],
        )
        with pytest.raises(UpstreamUnavailable):
            route_search.find_three_routes(ORIGIN, DESTINATION)

    def test_repeated_search_is_served_from_the_cache(self, mocked):
        fake = FakeOsrm(
            mocked,
            osrm_body(osrm_route(STRAIGHT), osrm_route(NORTH, 12_000)),
            vias=[osrm_body(osrm_route(SOUTH, 13_000))],
        )
        first = route_search.find_three_routes(ORIGIN, DESTINATION)
        calls = len(mocked.calls)
        assert route_search.find_three_routes(ORIGIN, DESTINATION) == first
        assert len(mocked.calls) == calls and fake.alternative_calls == 1


class TestViaPoints:
    def test_via_points_also_sit_at_one_third_and_two_thirds_of_the_trip(self):
        positions = {position for position, _ in route_search.VIA_POINTS}
        assert positions == {1 / 3, 0.5, 2 / 3}
        assert route_search.MAX_VIA_REQUESTS == len(route_search.VIA_POINTS) <= 12

    def test_nearest_detours_at_the_midpoint_are_tried_first(self):
        assert route_search.VIA_POINTS[:2] == ((0.5, 0.12), (0.5, -0.12))

    def test_a_via_point_at_one_third_is_offset_sideways_from_that_point(self):
        lat, lon = route_search.via_point(ORIGIN, DESTINATION, 0.25, position=1 / 3)
        assert lon == pytest.approx(-100.0 + 4.0 / 3)
        assert lat > 39.0
