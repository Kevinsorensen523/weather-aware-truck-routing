"""Route alternatives from the public OSRM server (up to 3 options).

Note: the public OSRM demo server uses a car profile; truck-specific
restrictions (height, weight, hazmat) are not modeled.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from routing.exceptions import NoRouteFound, UpstreamUnavailable
from routing.services.geo_utils import LatLon
from routing.services.geocoding import Location
from routing.services.http import get_json, service_url

MAX_ROUTE_OPTIONS = 3
METERS_PER_MILE = 1609.344
ROUTE_CACHE_TTL_SECONDS = 15 * 60
_OSRM_ERROR_STATUSES = (400,)


MAX_ROAD_NAME_LENGTH = 120
MAX_ROAD_ALIASES = 4


@dataclass(frozen=True)
class RoadSegment:
    """A stretch of the route on one road, e.g. I-70 from mile 14.2 to mile 612.0."""

    road: str
    names: tuple[str, ...]
    from_mile: float
    to_mile: float


@dataclass(frozen=True)
class RouteOption:
    route_id: int
    distance_miles: float
    duration_seconds: float
    summary: str
    coordinates: tuple[LatLon, ...]
    roads: tuple[RoadSegment, ...] = ()
    # (miles, car-profile seconds) per OSRM step, in driving order; empty if OSRM sent no steps.
    step_times: tuple[tuple[float, float], ...] = ()


def _format_ref(ref: str) -> str:
    """'I 70; US 40' -> 'I-70' (the first, primary route number)."""
    primary = ref.split(";")[0].strip()
    return re.sub(r"\s+", "-", primary)


def _clean(text: object) -> str:
    return str(text or "").strip()[:MAX_ROAD_NAME_LENGTH]


def _step_road(step: dict) -> tuple[str, str]:
    """(road label, street name) for one OSRM step; the label is '' for unnamed ramps."""
    name = _clean(step.get("name"))
    ref = _clean(step.get("ref"))
    return (_format_ref(ref) if ref else name), name


def group_roads(steps: Sequence[dict]) -> tuple[RoadSegment, ...]:
    """Collapse OSRM steps into consecutive road segments with mile ranges.

    Unnamed steps (ramps, forks) are folded into the road before them, or into the
    first named road when the route starts on one.
    """
    groups: list[tuple[str, list[str], float, float]] = []
    pending_start = 0.0
    mile = 0.0
    for step in steps:
        start, mile = mile, mile + float(step.get("distance") or 0.0) / METERS_PER_MILE
        road, name = _step_road(step)
        if not road:
            if groups:
                label, names, begin, _ = groups[-1]
                groups[-1] = (label, names, begin, mile)
            continue
        if groups and groups[-1][0] == road:
            label, names, begin, _ = groups[-1]
            groups[-1] = (label, names, begin, mile)
            if name and name != road and name not in names:
                names.append(name)
            continue
        begin = pending_start if not groups else start
        groups.append((road, [name] if name and name != road else [], begin, mile))
    return tuple(
        RoadSegment(
            road=label,
            names=tuple(names[:MAX_ROAD_ALIASES]),
            from_mile=round(begin, 1),
            to_mile=round(end, 1),
        )
        for label, names, begin, end in groups
    )


def _parse_route(index: int, raw: dict) -> RouteOption:
    coords = tuple((float(lat), float(lon)) for lon, lat in raw["geometry"]["coordinates"])
    if len(coords) < 2:
        raise ValueError("route geometry too short")
    legs = raw.get("legs") or [{}]
    steps = [step for leg in legs for step in (leg.get("steps") or []) if isinstance(step, dict)]
    return RouteOption(
        route_id=index,
        distance_miles=round(float(raw["distance"]) / METERS_PER_MILE, 2),
        duration_seconds=float(raw["duration"]),
        summary=str(legs[0].get("summary") or ""),
        coordinates=coords,
        roads=group_roads(steps),
        step_times=tuple(
            (float(step.get("distance") or 0.0) / METERS_PER_MILE, float(step.get("duration") or 0.0))
            for step in steps
        ),
    )


def _request(points: Sequence[LatLon], alternatives: int) -> object:
    path = "/route/v1/driving/" + ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
    params = {
        "alternatives": alternatives,
        "overview": "full",
        "geometries": "geojson",
        "steps": "true",
    }
    return get_json(
        service_url("OSRM_BASE_URL", path),
        params,
        service="routing",
        cache_ttl_seconds=ROUTE_CACHE_TTL_SECONDS,
        accept_status=_OSRM_ERROR_STATUSES,
    )


@dataclass(frozen=True)
class ViaRoute:
    option: RouteOption
    via_snap_miles: float  # how far OSRM moved the via point to reach a road


def fetch_route_via(origin: Location, via: LatLon, destination: Location, route_id: int) -> ViaRoute | None:
    """The fastest route through ``via``, or None when OSRM cannot route through it."""
    data = _request(((origin.lat, origin.lon), via, (destination.lat, destination.lon)), alternatives=0)
    if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
        return None
    try:
        waypoints = data.get("waypoints") or []
        snap_meters = float(waypoints[1].get("distance") or 0.0) if len(waypoints) > 1 else 0.0
        return ViaRoute(_parse_route(route_id, data["routes"][0]), snap_meters / METERS_PER_MILE)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise UpstreamUnavailable("The routing service returned an unexpected response.") from exc


def fetch_routes(origin: Location, destination: Location) -> tuple[RouteOption, ...]:
    data = _request(((origin.lat, origin.lon), (destination.lat, destination.lon)), MAX_ROUTE_OPTIONS)
    if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
        code = data.get("code") if isinstance(data, dict) else None
        raise NoRouteFound("No drivable route was found between these locations.", {"osrm_code": code})
    try:
        return tuple(
            _parse_route(i, raw) for i, raw in enumerate(data["routes"][:MAX_ROUTE_OPTIONS])
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamUnavailable("The routing service returned an unexpected response.") from exc
