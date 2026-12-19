"""Public geocoding (OpenStreetMap Nominatim) with caching and timeouts.

Inputs of the form ``"lat,lon"`` are parsed directly and never hit the network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from django.conf import settings

from routing.exceptions import LocationNotFound, UpstreamUnavailable, fingerprint
from routing.services.http import get_json, service_url

GEOCODE_CACHE_TTL_SECONDS = 24 * 60 * 60
_LAT_LON_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


@dataclass(frozen=True)
class Location:
    name: str
    lat: float
    lon: float


def parse_lat_lon(text: str) -> Optional[tuple[float, float]]:
    match = _LAT_LON_RE.match(text or "")
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def geocode(query: str) -> Location:
    coords = parse_lat_lon(query)
    if coords is not None:
        lat, lon = coords
        return Location(name=f"{lat:.4f}, {lon:.4f}", lat=lat, lon=lon)

    normalized = " ".join(query.split()).lower()
    params = {"q": normalized, "format": "jsonv2", "limit": 1}
    country_codes = settings.ROUTING_SERVICES["GEOCODING_COUNTRY_CODES"]
    if country_codes:
        params["countrycodes"] = country_codes

    results = get_json(
        service_url("GEOCODING_BASE_URL", "/search"),
        params,
        service="geocoding",
        cache_ttl_seconds=GEOCODE_CACHE_TTL_SECONDS,
        should_cache=lambda data: isinstance(data, list) and bool(data),
    )
    if not isinstance(results, list) or not results:
        raise LocationNotFound(
            f"Could not find a location for '{query}'.",
            {"query": query},
            log_context={"query_sha256": fingerprint(query)},
        )
    try:
        top = results[0]
        return Location(name=str(top.get("display_name", query)), lat=float(top["lat"]), lon=float(top["lon"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamUnavailable("The geocoding service returned an unexpected response.") from exc
