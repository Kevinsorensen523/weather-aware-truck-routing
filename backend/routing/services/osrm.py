"""Route alternatives from the public OSRM server (up to 3 options).

Note: the public OSRM demo server uses a car profile; truck-specific
restrictions (height, weight, hazmat) are not modeled.
"""
from __future__ import annotations

from dataclasses import dataclass

from routing.exceptions import NoRouteFound, UpstreamUnavailable
from routing.services.geo_utils import LatLon
from routing.services.geocoding import Location
from routing.services.http import get_json, service_url

MAX_ROUTE_OPTIONS = 3
METERS_PER_MILE = 1609.344
ROUTE_CACHE_TTL_SECONDS = 15 * 60
_OSRM_ERROR_STATUSES = (400,)


@dataclass(frozen=True)
class RouteOption:
    route_id: int
    distance_miles: float
    duration_seconds: float
    summary: str
    coordinates: tuple[LatLon, ...]


def _parse_route(index: int, raw: dict) -> RouteOption:
    coords = tuple((float(lat), float(lon)) for lon, lat in raw["geometry"]["coordinates"])
    if len(coords) < 2:
        raise ValueError("route geometry too short")
    legs = raw.get("legs") or [{}]
    return RouteOption(
        route_id=index,
        distance_miles=round(float(raw["distance"]) / METERS_PER_MILE, 2),
        duration_seconds=float(raw["duration"]),
        summary=str(legs[0].get("summary") or ""),
        coordinates=coords,
    )


def fetch_routes(origin: Location, destination: Location) -> tuple[RouteOption, ...]:
    path = (
        f"/route/v1/driving/{origin.lon:.6f},{origin.lat:.6f};"
        f"{destination.lon:.6f},{destination.lat:.6f}"
    )
    params = {
        "alternatives": MAX_ROUTE_OPTIONS,
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
    }
    data = get_json(
        service_url("OSRM_BASE_URL", path),
        params,
        service="routing",
        cache_ttl_seconds=ROUTE_CACHE_TTL_SECONDS,
        accept_status=_OSRM_ERROR_STATUSES,
    )
    if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
        code = data.get("code") if isinstance(data, dict) else None
        raise NoRouteFound("No drivable route was found between these locations.", {"osrm_code": code})
    try:
        return tuple(
            _parse_route(i, raw) for i, raw in enumerate(data["routes"][:MAX_ROUTE_OPTIONS])
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamUnavailable("The routing service returned an unexpected response.") from exc
