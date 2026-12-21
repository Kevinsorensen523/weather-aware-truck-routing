"""Shared fixtures. Every external HTTP call is mocked with ``responses``."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.core.cache import cache

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL_PREFIX = "https://router.project-osrm.org/route/v1/driving/"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
NWS_ALERTS_URL = "https://api.weather.gov/alerts/active"

CHICAGO = {"lat": "41.8781", "lon": "-87.6298", "display_name": "Chicago, Cook County, Illinois, United States"}
ST_LOUIS = {"lat": "38.6270", "lon": "-90.1994", "display_name": "St. Louis, Missouri, United States"}

# Route 0 runs east of the storm; route 1 is shorter but crosses the windy zone (lon < -90.3).
ROUTE_EAST = [[-87.6298, 41.8781], [-88.9000, 40.0000], [-90.1994, 38.6270]]
ROUTE_WEST = [[-87.6298, 41.8781], [-90.5000, 41.0000], [-90.1994, 38.6270]]
# A third, slower corridor further east, so the default trip has three distinct routes.
ROUTE_FAR_EAST = [[-87.6298, 41.8781], [-87.7000, 39.6000], [-90.1994, 38.6270]]
WINDY_LON_THRESHOLD = -90.3


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mocked():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps


def future_departure(hours: int = 2) -> datetime:
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return now + timedelta(hours=hours)


def osrm_payload(routes=None):
    routes = routes or [
        {"coords": ROUTE_EAST, "distance": 480_000, "duration": 18_000, "summary": "I 55"},
        {"coords": ROUTE_WEST, "distance": 450_000, "duration": 16_000, "summary": "I 74, I 55"},
        {"coords": ROUTE_FAR_EAST, "distance": 530_000, "duration": 20_000, "summary": "I 57, I 64"},
    ]
    return {
        "code": "Ok",
        "routes": [
            {
                "distance": r["distance"],
                "duration": r["duration"],
                "geometry": {"type": "LineString", "coordinates": r["coords"]},
                "legs": [{"summary": r["summary"]}],
            }
            for r in routes
        ],
    }


def _hours(start: str, end: str) -> list[str]:
    fmt = "%Y-%m-%dT%H:%M"
    cur, stop = datetime.strptime(start, fmt), datetime.strptime(end, fmt)
    out = []
    while cur <= stop:
        out.append(cur.strftime(fmt))
        cur += timedelta(hours=1)
    return out


GUST_OFFSET_MPH = 12.0


def open_meteo_callback(wind_fn=None, rain=0.0, snow=0.0, gusts=True):
    """Build a callback that returns synthetic hourly data for every requested point.

    Gusts are sustained wind + ``GUST_OFFSET_MPH``; ``gusts=False`` omits the column.
    """
    wind_fn = wind_fn or (lambda lat, lon: 8.0)

    def _callback(request):
        query = parse_qs(urlparse(request.url).query)
        lats = [float(v) for v in query["latitude"][0].split(",")]
        lons = [float(v) for v in query["longitude"][0].split(",")]
        times = _hours(query["start_hour"][0], query["end_hour"][0])
        bodies = [
            {
                "latitude": lat,
                "longitude": lon,
                "hourly": {
                    "time": times,
                    "wind_speed_10m": [wind_fn(lat, lon)] * len(times),
                    "rain": [rain] * len(times),
                    "showers": [0.0] * len(times),
                    "snowfall": [snow] * len(times),
                    **(
                        {"wind_gusts_10m": [wind_fn(lat, lon) + GUST_OFFSET_MPH] * len(times)}
                        if gusts
                        else {}
                    ),
                },
            }
            for lat, lon in zip(lats, lons)
        ]
        body = bodies if len(bodies) > 1 else bodies[0]
        return 200, {"Content-Type": "application/json"}, json.dumps(body)

    return _callback


def windy_west(lat: float, lon: float) -> float:
    return 50.0 if lon < WINDY_LON_THRESHOLD else 8.0


def nws_alert_feature(alert_id="urn:test:1", event="High Wind Warning", severity="Severe"):
    return {
        "id": alert_id,
        "properties": {
            "id": alert_id, "event": event, "severity": severity,
            "headline": f"{event} issued by NWS Test", "areaDesc": "Test County",
            "onset": "2026-12-19T00:00:00-06:00", "ends": "2026-12-20T00:00:00-06:00",
        },
    }


def nws_callback(alert_fn=None):
    """NWS /alerts/active mock; ``alert_fn(lat, lon)`` returns the features for a point."""
    alert_fn = alert_fn or (lambda lat, lon: [])

    def _callback(request):
        lat, lon = (float(v) for v in parse_qs(urlparse(request.url).query)["point"][0].split(","))
        body = {"type": "FeatureCollection", "features": alert_fn(lat, lon)}
        return 200, {"Content-Type": "application/geo+json"}, json.dumps(body)

    return _callback


def register_happy_path(rsps, wind_fn=None, osrm=None, rain=0.0, snow=0.0, alert_fn=None, weather=None):
    """Mock every upstream; ``weather`` replaces the Open-Meteo callback (e.g. weather that changes by hour)."""
    def _geocode(request):
        q = parse_qs(urlparse(request.url).query)["q"][0].lower()
        hit = CHICAGO if "chicago" in q else ST_LOUIS if "louis" in q else None
        return 200, {"Content-Type": "application/json"}, json.dumps([hit] if hit else [])

    rsps.add_callback(responses.GET, NOMINATIM_URL, callback=_geocode)
    rsps.add(
        responses.GET,
        __import__("re").compile(OSRM_URL_PREFIX.replace(".", r"\.") + ".*"),
        json=osrm or osrm_payload(),
    )
    rsps.add_callback(
        responses.GET, OPEN_METEO_URL, callback=weather or open_meteo_callback(wind_fn, rain=rain, snow=snow)
    )
    rsps.add_callback(responses.GET, NWS_ALERTS_URL, callback=nws_callback(alert_fn))
