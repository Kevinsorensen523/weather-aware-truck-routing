"""Exactly three distinct routes for every plan.

OSRM's own alternatives come first. When fewer than three of them are usable
and distinct, a bounded search asks OSRM for the fastest route through via
points placed to either side of the straight line between the endpoints.
Weather is fetched only after this search has picked the three routes.

Distinctness ignores vertex density and direction: every route is resampled
each ``SAMPLE_SPACING_MILES``, and a sample is *shared* when the other route
passes within ``DISTINCT_TOLERANCE_MILES``. Half a mile treats both
carriageways of a divided highway, or a frontage road, as the same corridor.
Two routes are distinct when at least ``MIN_DISTINCT_FRACTION`` of each one's
length is not shared with the other.
"""
from __future__ import annotations

import itertools
import math
import time
from dataclasses import replace
from typing import Any, Callable, Iterator, Mapping, Optional, Sequence, TypeVar

from django.conf import settings

from routing.exceptions import InsufficientDistinctRoutes
from routing.services import ors, osrm
from routing.services.geo_utils import LatLon, haversine_miles
from routing.services.geocoding import Location

REQUIRED_ROUTES = 3
SAMPLE_SPACING_MILES = 0.25
DISTINCT_TOLERANCE_MILES = 0.5
MIN_DISTINCT_FRACTION = 0.20
MAX_DURATION_RATIO = 1.6  # of the fastest route the router returns for the trip
MAX_ENDPOINT_DRIFT_MILES = 1.0
MAX_VIA_SNAP_MILES = 15.0  # a via point OSRM had to move further than this is off the road network
LOOP_MIN_GAP_MILES = 5.0  # two parts of one route this far apart along it must not touch...
MAX_LOOP_FRACTION = 0.02  # ...for more than this share of its length
# Via points as (position along the trip, sideways offset), both as shares of the straight-line
# distance; a positive offset is left of the direction of travel. Points at one third and two
# thirds find corridors that split early or late. The nearest detours are tried first.
VIA_POINTS = (
    (0.5, 0.12), (0.5, -0.12), (0.5, 0.25), (0.5, -0.25),
    (1 / 3, 0.2), (1 / 3, -0.2), (2 / 3, 0.2), (2 / 3, -0.2),
    (0.5, 0.38), (0.5, -0.38),
)
MAX_VIA_REQUESTS = len(VIA_POINTS)
SEARCH_BUDGET_SECONDS = 25.0
MILES_PER_DEGREE = 69.0
# Grid cells are larger than the tolerance so that the 3x3 neighbourhood still covers it
# where the fixed-latitude projection stretches distances (up to ~1.4x across the US).
_GRID_CELL_MILES = DISTINCT_TOLERANCE_MILES * 1.5

T = TypeVar("T")


def _interpolate(a: LatLon, b: LatLon, fraction: float) -> LatLon:
    return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)


def resample(coords: Sequence[LatLon], spacing: float = SAMPLE_SPACING_MILES) -> tuple[LatLon, ...]:
    """Points every ``spacing`` miles along the line, plus its last point."""
    points = [coords[0]]
    since_last = 0.0
    for a, b in zip(coords, coords[1:]):
        length = haversine_miles(a[0], a[1], b[0], b[1])
        position = spacing - since_last
        while position <= length:
            points.append(_interpolate(a, b, position / length))
            position += spacing
        since_last = length - (position - spacing)
    if points[-1] != coords[-1]:
        points.append(coords[-1])
    return tuple(points)


class _Shape:
    """A route's resampled points with a spatial grid for nearby-point lookups."""

    def __init__(self, option: osrm.RouteOption) -> None:
        self.option = option
        self.points = resample(option.coordinates)
        self._x_scale = MILES_PER_DEGREE * math.cos(math.radians(self.points[0][0]))
        self._grid: dict[tuple[int, int], list[int]] = {}
        for index, point in enumerate(self.points):
            self._grid.setdefault(self._cell(point), []).append(index)

    def _cell(self, point: LatLon) -> tuple[int, int]:
        return (
            math.floor(point[1] * self._x_scale / _GRID_CELL_MILES),
            math.floor(point[0] * MILES_PER_DEGREE / _GRID_CELL_MILES),
        )

    def nearby(self, point: LatLon) -> Iterator[int]:
        """Indexes of this route's points within the tolerance of ``point``."""
        cx, cy = self._cell(point)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for index in self._grid.get((cx + dx, cy + dy), ()):
                    other = self.points[index]
                    if haversine_miles(point[0], point[1], other[0], other[1]) <= DISTINCT_TOLERANCE_MILES:
                        yield index


def _distinct(a: _Shape, b: _Shape) -> float:
    unshared = sum(1 for point in a.points if next(b.nearby(point), None) is None)
    return unshared / len(a.points)


def _are_distinct(a: _Shape, b: _Shape) -> bool:
    return _distinct(a, b) >= MIN_DISTINCT_FRACTION and _distinct(b, a) >= MIN_DISTINCT_FRACTION


def distinct_fraction(route: osrm.RouteOption, other: osrm.RouteOption) -> float:
    """Share of ``route``'s length farther than the tolerance from ``other``."""
    return _distinct(_Shape(route), _Shape(other))


def are_distinct(a: osrm.RouteOption, b: osrm.RouteOption) -> bool:
    return _are_distinct(_Shape(a), _Shape(b))


def _has_loop(shape: _Shape) -> bool:
    gap = LOOP_MIN_GAP_MILES / SAMPLE_SPACING_MILES
    touching = sum(
        1 for i, point in enumerate(shape.points) if any(abs(i - j) > gap for j in shape.nearby(point))
    )
    return touching / len(shape.points) > MAX_LOOP_FRACTION


def has_loop(option: osrm.RouteOption) -> bool:
    """True when the route doubles back over itself, e.g. out and back to reach a via point."""
    return _has_loop(_Shape(option))


def _ends_match(option: osrm.RouteOption, fastest: osrm.RouteOption) -> bool:
    return all(
        haversine_miles(p[0], p[1], q[0], q[1]) <= MAX_ENDPOINT_DRIFT_MILES
        for p, q in ((option.coordinates[0], fastest.coordinates[0]),
                     (option.coordinates[-1], fastest.coordinates[-1]))
    )


def _acceptable(shape: _Shape, fastest: osrm.RouteOption) -> bool:
    option = shape.option
    return (
        option.duration_seconds <= fastest.duration_seconds * MAX_DURATION_RATIO
        and _ends_match(option, fastest)
        and not _has_loop(shape)
    )


def is_acceptable(option: osrm.RouteOption, fastest: osrm.RouteOption) -> bool:
    """Within the duration cap, same endpoints as the fastest route, and no loop."""
    return _acceptable(_Shape(option), fastest)


def select_compatible(items: Sequence[T], size: int, compatible: Callable[[T, T], bool]) -> Optional[tuple[T, ...]]:
    """The first ``size`` items, in order, that are pairwise compatible; None if there are none.

    Every combination is checked, because a greedy pick can block a valid set.
    """
    for combo in itertools.combinations(items, size):
        if all(compatible(a, b) for a, b in itertools.combinations(combo, 2)):
            return combo
    return None


class _Pool:
    """Accepted candidates, with pairwise distinctness computed once per pair."""

    def __init__(self) -> None:
        self.shapes: list[_Shape] = []
        self._pairs: dict[tuple[int, int], bool] = {}

    def add(self, shape: _Shape) -> None:
        self.shapes.append(shape)

    def _compatible(self, a: int, b: int) -> bool:
        if (a, b) not in self._pairs:
            self._pairs[(a, b)] = _are_distinct(self.shapes[a], self.shapes[b])
        return self._pairs[(a, b)]

    def choose(self, size: int = REQUIRED_ROUTES) -> Optional[tuple[_Shape, ...]]:
        found = select_compatible(range(len(self.shapes)), size, self._compatible)
        return None if found is None else tuple(self.shapes[i] for i in found)

    def largest_set(self) -> int:
        return next((size for size in range(REQUIRED_ROUTES - 1, 0, -1) if self.choose(size)), 0)


def via_point(origin: Location, destination: Location, offset: float, position: float = 0.5) -> LatLon:
    """The point ``position`` of the way along the straight line, moved sideways by ``offset``
    times the straight-line distance."""
    x_scale = math.cos(math.radians((origin.lat + destination.lat) / 2))
    dx = (destination.lon - origin.lon) * x_scale
    dy = destination.lat - origin.lat
    base_lat = origin.lat + (destination.lat - origin.lat) * position
    base_lon = origin.lon + (destination.lon - origin.lon) * position
    return (base_lat + dx * offset, base_lon - dy * offset / x_scale)


def _uses_trucks() -> bool:
    return bool(settings.ROUTING_SERVICES.get("ORS_API_KEY"))


def routing_profile() -> str:
    """Which road network the routes come from, as shown in the plan's timing model."""
    return "truck (openrouteservice driving-hgv)" if _uses_trucks() else "car (OSRM, truck speed cap only)"


def _fetch_routes(origin: Location, destination: Location, truck: Optional[Mapping[str, Any]]):
    if _uses_trucks():
        return ors.fetch_routes(origin, destination, truck or ors.restrictions(0, False))
    return osrm.fetch_routes(origin, destination)


def _fetch_via(origin: Location, via: LatLon, destination: Location, route_id: int, truck):
    if _uses_trucks():
        return ors.fetch_route_via(origin, via, destination, route_id, truck or ors.restrictions(0, False))
    return osrm.fetch_route_via(origin, via, destination, route_id)


def _via_candidate(origin: Location, destination: Location, position: float, offset: float, route_id: int,
                   truck: Optional[Mapping[str, Any]] = None) -> Optional[_Shape]:
    via = via_point(origin, destination, offset, position=position)
    found = _fetch_via(origin, via, destination, route_id, truck)
    if found is None or found.via_snap_miles > MAX_VIA_SNAP_MILES:
        return None
    return _Shape(found.option)


def find_three_routes(
    origin: Location, destination: Location, clock: Callable[[], float] = time.monotonic,
    truck: Optional[Mapping[str, Any]] = None,
) -> tuple[osrm.RouteOption, ...]:
    """Three pairwise-distinct routes, numbered 0-2 in search order.

    Raises InsufficientDistinctRoutes when the bounded search finds fewer; upstream
    failures propagate unchanged.
    """
    initial = _fetch_routes(origin, destination, truck)
    fastest = min(initial, key=lambda option: option.duration_seconds)
    pool = _Pool()
    for option in initial:
        shape = _Shape(option)
        if _acceptable(shape, fastest):
            pool.add(shape)

    chosen = pool.choose()
    started = clock()
    via_requests = 0
    for position, offset in VIA_POINTS:
        if chosen or clock() - started > SEARCH_BUDGET_SECONDS:
            break
        shape = _via_candidate(origin, destination, position, offset, route_id=len(initial) + via_requests, truck=truck)
        via_requests += 1
        if shape is not None and _acceptable(shape, fastest):
            pool.add(shape)
            chosen = pool.choose()

    if not chosen:
        raise InsufficientDistinctRoutes(
            "Three distinct routes could not be found. Try a different origin or destination.",
            {"required_routes": REQUIRED_ROUTES, "found_routes": pool.largest_set()},
            log_context={"candidates": len(pool.shapes), "via_requests": via_requests},
        )
    return tuple(replace(shape.option, route_id=index) for index, shape in enumerate(chosen))
