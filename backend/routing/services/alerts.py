"""Active official alerts from the US National Weather Service along each route.

Alerts are supplementary information for the driver. They never change a
checkpoint's risk level or the route ranking, and a failed lookup never fails
the plan: the response reports ``alerts_status`` instead.

NWS alerts describe conditions *now* (or a stated onset/end window); they are
not forecast at each checkpoint's ETA the way the risk model is.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from django.conf import settings

from routing.exceptions import ServiceError
from routing.services.http import get_json, service_url

ALERTS_CACHE_TTL_SECONDS = 10 * 60
POINT_DECIMALS = 2  # ~1 km; NWS resolves a point to its forecast zone
MAX_POINTS_PER_ROUTE = 30  # ~every 75 mi on a 2,200-mi route
MAX_ALERTS_PER_ROUTE = 10
MAX_TEXT_LENGTH = 300
_NOT_COVERED_STATUSES = (400, 404)  # points outside NWS coverage (e.g. outside the US)
SEVERITY_ORDER = ("Extreme", "Severe", "Moderate", "Minor", "Unknown")

STATUS_OK = "ok"
STATUS_PARTIAL = "partial"
STATUS_UNAVAILABLE = "unavailable"
STATUS_DISABLED = "disabled"

Point = tuple[float, float]


@dataclass(frozen=True)
class Alert:
    alert_id: str
    event: str
    severity: str
    headline: str
    area: str
    starts: Optional[str]
    ends: Optional[str]


@dataclass(frozen=True)
class RouteAlert:
    alert: Alert
    from_mile: float
    to_mile: float


@dataclass(frozen=True)
class AlertsResult:
    status: str
    by_route: tuple[tuple[RouteAlert, ...], ...]


def _text(value: Any) -> str:
    return str(value or "").strip()[:MAX_TEXT_LENGTH]


def _optional_text(value: Any) -> Optional[str]:
    return _text(value) or None


def _severity(value: Any) -> str:
    text = _text(value)
    return text if text in SEVERITY_ORDER else "Unknown"


def _parse_alert(feature: Any) -> Optional[Alert]:
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties")
    if not isinstance(props, dict):
        return None
    alert_id = _text(props.get("id") or feature.get("id"))
    event = _text(props.get("event"))
    if not alert_id or not event:
        return None
    return Alert(
        alert_id=alert_id,
        event=event,
        severity=_severity(props.get("severity")),
        headline=_text(props.get("headline")) or event,
        area=_text(props.get("areaDesc")),
        starts=_optional_text(props.get("onset") or props.get("effective")),
        ends=_optional_text(props.get("ends") or props.get("expires")),
    )


def _point_key(lat: float, lon: float) -> Point:
    return (round(lat, POINT_DECIMALS), round(lon, POINT_DECIMALS))


def fetch_point_alerts(point: Point) -> tuple[Alert, ...]:
    """Active alerts for one point; raises ``ServiceError`` when NWS cannot be reached."""
    lat, lon = point
    data = get_json(
        service_url("NWS_BASE_URL", "/alerts/active"),
        {"point": f"{lat:.{POINT_DECIMALS}f},{lon:.{POINT_DECIMALS}f}"},
        service="alerts",
        cache_ttl_seconds=ALERTS_CACHE_TTL_SECONDS,
        accept_status=_NOT_COVERED_STATUSES,
        timeout_seconds=settings.ROUTING_SERVICES["ALERTS_TIMEOUT_SECONDS"],
    )
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        return ()
    parsed = (_parse_alert(feature) for feature in features)
    return tuple(alert for alert in parsed if alert is not None)


def _evenly_spaced(items: Sequence[Any], limit: int) -> list[Any]:
    if len(items) <= limit:
        return list(items)
    step = (len(items) - 1) / (limit - 1)
    return [items[round(i * step)] for i in range(limit)]


def _route_alerts(
    stops: Sequence[tuple[float, Point]], found: dict[Point, tuple[Alert, ...]]
) -> tuple[RouteAlert, ...]:
    """Merge per-point alerts into one entry per alert with the miles where it applies."""
    spans: dict[str, tuple[Alert, float, float]] = {}
    for mile, key in stops:
        for alert in found.get(key, ()):
            known = spans.get(alert.alert_id)
            start, end = (mile, mile) if known is None else (min(known[1], mile), max(known[2], mile))
            spans[alert.alert_id] = (alert, start, end)
    ordered = sorted(spans.values(), key=lambda s: (SEVERITY_ORDER.index(s[0].severity), s[1]))
    return tuple(
        RouteAlert(alert=alert, from_mile=round(start, 1), to_mile=round(end, 1))
        for alert, start, end in ordered[:MAX_ALERTS_PER_ROUTE]
    )


def fetch_route_alerts(routes: Sequence[Sequence[tuple[float, float, float]]]) -> AlertsResult:
    """Alerts for each route, given its checkpoints as ``(mile, lat, lon)``.

    Each route is checked at up to ``MAX_POINTS_PER_ROUTE`` evenly spaced points;
    identical points across routes are looked up once.
    """
    if not settings.ROUTING_SERVICES["ALERTS_ENABLED"]:
        return AlertsResult(STATUS_DISABLED, tuple(() for _ in routes))

    stops_by_route = [
        [(mile, _point_key(lat, lon)) for mile, lat, lon in _evenly_spaced(route, MAX_POINTS_PER_ROUTE)]
        for route in routes
    ]
    unique = list(dict.fromkeys(key for stops in stops_by_route for _, key in stops))
    if not unique:
        return AlertsResult(STATUS_OK, tuple(() for _ in routes))

    def lookup(point: Point) -> Optional[tuple[Alert, ...]]:
        try:
            return fetch_point_alerts(point)
        except ServiceError:
            return None  # logged by the HTTP helper; reported through ``status``

    workers = min(settings.ROUTING_SERVICES["ALERTS_MAX_CONCURRENCY"], len(unique))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nws-alerts") as pool:
        results = dict(zip(unique, pool.map(lookup, unique)))

    failed = sum(1 for value in results.values() if value is None)
    if failed == len(unique):
        status = STATUS_UNAVAILABLE
    elif failed:
        status = STATUS_PARTIAL
    else:
        status = STATUS_OK
    found = {key: value for key, value in results.items() if value is not None}
    return AlertsResult(status, tuple(_route_alerts(stops, found) for stops in stops_by_route))
