"""Truck routes from openrouteservice (driving-hgv profile), used when ORS_API_KEY is set.

The truck is a standard US tractor with a 53 ft trailer. Its gross weight is the
load plus ``TRUCK_TARE_LB``, so a heavier load avoids more weight-limited roads.
Alternatives on the hosted API are limited to trips under 100 km, so this module
returns one route per request; route_search adds the other two through via points.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from django.conf import settings

from routing.exceptions import NoRouteFound, UpstreamUnavailable
from routing.services.geo_utils import LatLon
from routing.services.geocoding import Location
from routing.services.http import post_json, service_url
from routing.services.osrm import METERS_PER_MILE, ROUTE_CACHE_TTL_SECONDS, RouteOption, ViaRoute, group_roads

TRUCK_HEIGHT_M = 4.11  # 13 ft 6 in
TRUCK_WIDTH_M = 2.59  # 8 ft 6 in
TRUCK_LENGTH_M = 21.95  # 72 ft: tractor plus a 53 ft trailer
TRUCK_TARE_LB = 35_000  # empty tractor and trailer
LB_PER_TONNE = 2204.62
VIA_SNAP_RADIUS_M = 15 * METERS_PER_MILE  # matches route_search.MAX_VIA_SNAP_MILES
_UNROUTABLE_CODES = {2009, 2010}  # route not found, point not found
_ERROR_STATUSES = (400, 404)
_UNNAMED = {"", "-"}


def restrictions(load_weight_lb: float, hazmat: bool) -> dict[str, Any]:
    """The truck's dimensions and gross weight, as ORS profile restrictions (metres, tonnes)."""
    return {
        "height": TRUCK_HEIGHT_M, "width": TRUCK_WIDTH_M, "length": TRUCK_LENGTH_M,
        "weight": round((load_weight_lb + TRUCK_TARE_LB) / LB_PER_TONNE, 2), "hazmat": bool(hazmat),
    }


def _post(points: Sequence[LatLon], truck: Mapping[str, Any], radiuses: Optional[list[float]] = None) -> Any:
    body: dict[str, Any] = {
        "coordinates": [[lon, lat] for lat, lon in points],
        "instructions": True,
        "options": {"vehicle_type": "hgv", "profile_params": {"restrictions": dict(truck)}},
    }
    if radiuses is not None:
        body["radiuses"] = radiuses
    return post_json(
        service_url("ORS_BASE_URL", "/v2/directions/driving-hgv/geojson"), body,
        service="routing", cache_ttl_seconds=ROUTE_CACHE_TTL_SECONDS,
        headers={"Authorization": settings.ROUTING_SERVICES["ORS_API_KEY"]},
        accept_status=_ERROR_STATUSES,
    )


def _unroutable(data: Any) -> bool:
    error = data.get("error") if isinstance(data, dict) else None
    return isinstance(error, dict) and error.get("code") in _UNROUTABLE_CODES


def _step(raw: dict) -> dict:
    name = str(raw.get("name") or "").strip()
    return {"distance": raw.get("distance"), "duration": raw.get("duration"), "name": "" if name in _UNNAMED else name}


def _parse(route_id: int, feature: dict) -> RouteOption:
    coords = tuple((float(lat), float(lon)) for lon, lat, *_ in feature["geometry"]["coordinates"])
    if len(coords) < 2:
        raise ValueError("route geometry too short")
    props = feature["properties"]
    steps = [_step(s) for seg in props.get("segments") or [] for s in seg.get("steps") or [] if isinstance(s, dict)]
    return RouteOption(
        route_id=route_id,
        distance_miles=round(float(props["summary"]["distance"]) / METERS_PER_MILE, 2),
        duration_seconds=float(props["summary"]["duration"]),
        summary="",
        coordinates=coords,
        roads=group_roads(steps),
        step_times=tuple(
            (float(s["distance"] or 0.0) / METERS_PER_MILE, float(s["duration"] or 0.0)) for s in steps
        ),
    )


def _first_route(data: Any, route_id: int) -> RouteOption:
    try:
        return _parse(route_id, data["features"][0])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise UpstreamUnavailable("The routing service returned an unexpected response.") from exc


def fetch_routes(origin: Location, destination: Location, truck: Mapping[str, Any]) -> tuple[RouteOption, ...]:
    data = _post(((origin.lat, origin.lon), (destination.lat, destination.lon)), truck)
    if _unroutable(data):
        raise NoRouteFound("No truck route was found between these locations.", {"ors_code": data["error"]["code"]})
    return (_first_route(data, 0),)


def fetch_route_via(
    origin: Location, via: LatLon, destination: Location, route_id: int, truck: Mapping[str, Any]
) -> ViaRoute | None:
    """The fastest truck route through ``via``; None when no truck road is near it."""
    points = ((origin.lat, origin.lon), via, (destination.lat, destination.lon))
    data = _post(points, truck, radiuses=[-1, VIA_SNAP_RADIUS_M, -1])
    if _unroutable(data):
        return None
    return ViaRoute(_first_route(data, route_id), via_snap_miles=0.0)
