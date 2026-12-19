"""Orchestrates geocoding -> routing -> weather -> risk -> ranking.

This is the only module that combines services; views call ``plan_routes``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence, TypeVar

from django.conf import settings

from routing.exceptions import LocationNotFound, TooManyCheckpoints
from routing.services import geocoding, osrm, weather
from routing.services.geo_utils import (
    ALLOWED_SAMPLING_INTERVALS_MILES,
    TimedCheckpoint,
    attach_etas,
    sample_checkpoints,
)
from routing.services.risk_engine import (
    CRITERION_AVERAGE,
    CRITERION_HIGH,
    CRITERION_ONLY,
    CRITERION_SEVERE,
    CRITERION_TIME,
    CheckpointRisk,
    RankedRoute,
    RecommendationDecision,
    RiskLevel,
    RouteRiskInput,
    aggregate_segment_miles,
    classify_checkpoint,
    explain_recommendation,
    rank_routes,
)

HEATMAP_HOURS = 48
HEATMAP_MAX_POINTS = 30
COORD_DECIMALS = 5
T = TypeVar("T")


@dataclass(frozen=True)
class PlanRequest:
    origin: str
    destination: str
    departure_datetime: datetime
    load_weight_lb: float
    sampling_interval_miles: int


@dataclass(frozen=True)
class CheckpointResult:
    checkpoint: TimedCheckpoint
    sample: Optional[weather.WeatherSample]
    risk: CheckpointRisk


@dataclass(frozen=True)
class RouteAnalysis:
    option: osrm.RouteOption
    checkpoints: tuple[CheckpointResult, ...]
    segment_miles: dict[str, float]
    heatmap: dict[str, Any]


def iso(when: datetime) -> str:
    utc = when.astimezone(timezone.utc).replace(microsecond=0)
    return utc.isoformat().replace("+00:00", "Z")


def route_label(route_id: int) -> str:
    return f"Route {chr(ord('A') + route_id)}"


def level_json(level: Optional[RiskLevel]) -> Optional[dict[str, Any]]:
    return None if level is None else {"level": int(level), "label": level.label}


def downsample(items: Sequence[T], max_items: int) -> list[T]:
    """Evenly spaced subset that always keeps the first and last element."""
    if len(items) <= max_items:
        return list(items)
    step = (len(items) - 1) / (max_items - 1)
    return [items[round(i * step)] for i in range(max_items)]


def _classify_sample(sample: Optional[weather.WeatherSample], load_lb: float) -> CheckpointRisk:
    if sample is None:
        return classify_checkpoint(None, None, None, load_lb)
    return classify_checkpoint(sample.wind_mph, sample.rain_in_hr, sample.snow_in_hr, load_lb)


def _build_heatmap(
    timed: Sequence[TimedCheckpoint],
    series: Sequence[weather.HourlySeries],
    start: datetime,
    load_lb: float,
) -> dict[str, Any]:
    hours = [start + timedelta(hours=h) for h in range(HEATMAP_HOURS + 1)]
    indices = downsample(list(range(len(timed))), HEATMAP_MAX_POINTS)
    risk_rows = []
    for idx in indices:
        row = [_classify_sample(series[idx].at(hour), load_lb).overall for hour in hours]
        risk_rows.append([None if lvl is None else int(lvl) for lvl in row])
    return {
        "hour_offsets": list(range(HEATMAP_HOURS + 1)),
        "hours": [iso(h) for h in hours],
        "points": [
            {"lat": round(timed[i].lat, COORD_DECIMALS), "lon": round(timed[i].lon, COORD_DECIMALS),
             "mile": round(timed[i].mile, 1)}
            for i in indices
        ],
        "risk": risk_rows,
    }


def _check_checkpoint_cap(options: Sequence[osrm.RouteOption], counts: Sequence[int], interval: int) -> None:
    cap = settings.ROUTING_SERVICES["MAX_CHECKPOINTS_PER_ROUTE"]
    required = max(counts)
    if required <= cap:
        return
    longest = options[counts.index(required)]
    fitting = [
        i for i in ALLOWED_SAMPLING_INTERVALS_MILES
        if i > interval and len(sample_checkpoints(longest.coordinates, i)) <= cap
    ]
    if fitting:
        message = (
            f"This route needs {required} checkpoints at {interval} mi; the limit is {cap}. "
            f"Choose {fitting[0]} mi or a shorter trip."
        )
    else:
        message = (
            f"This route is too long to analyze: it needs {required} checkpoints at {interval} mi "
            f"and the limit is {cap}. Choose a shorter trip."
        )
    raise TooManyCheckpoints(
        message,
        {"sampling_interval_miles": [message], "max_checkpoints": cap, "required_checkpoints": required},
    )


def _analyze_route(
    option: osrm.RouteOption,
    timed: Sequence[TimedCheckpoint],
    series: Sequence[weather.HourlySeries],
    window_start: datetime,
    request: PlanRequest,
) -> RouteAnalysis:
    results = []
    for checkpoint, point_series in zip(timed, series):
        sample = point_series.at(checkpoint.eta)
        results.append(CheckpointResult(checkpoint, sample, _classify_sample(sample, request.load_weight_lb)))

    return RouteAnalysis(
        option=option,
        checkpoints=tuple(results),
        segment_miles=aggregate_segment_miles([(r.checkpoint.mile, r.risk.overall) for r in results]),
        heatmap=_build_heatmap(timed, series, window_start, request.load_weight_lb),
    )


def _analyze_routes(options: Sequence[osrm.RouteOption], request: PlanRequest) -> dict[int, RouteAnalysis]:
    """Sample every route, enforce the checkpoint cap, then fetch all weather in one parallel call."""
    timed_by_route = [
        attach_etas(
            sample_checkpoints(option.coordinates, request.sampling_interval_miles),
            request.departure_datetime,
            option.duration_seconds,
        )
        for option in options
    ]
    _check_checkpoint_cap(options, [len(t) for t in timed_by_route], request.sampling_interval_miles)

    window_start = weather.floor_hour(request.departure_datetime)
    last_eta = max(t[-1].eta for t in timed_by_route)
    window_end = max(window_start + timedelta(hours=HEATMAP_HOURS), last_eta + timedelta(hours=1))
    points = [(c.lat, c.lon) for timed in timed_by_route for c in timed]
    all_series = weather.fetch_hourly_forecasts(points, window_start, window_end)

    analyses: dict[int, RouteAnalysis] = {}
    offset = 0
    for option, timed in zip(options, timed_by_route):
        series = all_series[offset : offset + len(timed)]
        offset += len(timed)
        analyses[option.route_id] = _analyze_route(option, timed, series, window_start, request)
    return analyses


def _checkpoint_json(index: int, result: CheckpointResult) -> dict[str, Any]:
    c, sample, risk = result.checkpoint, result.sample, result.risk
    return {
        "index": index,
        "lat": round(c.lat, COORD_DECIMALS),
        "lon": round(c.lon, COORD_DECIMALS),
        "mile": round(c.mile, 1),
        "eta": iso(c.eta),
        "weather": {
            "wind_mph": None if sample is None else sample.wind_mph,
            "rain_in_hr": None if sample is None else sample.rain_in_hr,
            "snow_in_hr": None if sample is None else sample.snow_in_hr,
            # Supplementary only: gusts never change the risk level or ranking.
            "gust_mph": None if sample is None else sample.gust_mph,
            "forecast_time": None if sample is None else iso(sample.forecast_time),
        },
        "risk": {
            "overall": level_json(risk.overall),
            "wind": level_json(risk.wind),
            "rain": level_json(risk.rain),
            "snow": level_json(risk.snow),
            "drivers": list(risk.drivers),
        },
    }


def _route_json(analysis: RouteAnalysis, ranked: RankedRoute, departure: datetime) -> dict[str, Any]:
    option = analysis.option
    return {
        "route_id": option.route_id,
        "label": route_label(option.route_id),
        "rank": ranked.rank,
        "is_recommended": ranked.is_recommended,
        "is_travelable": ranked.is_travelable,
        "summary": option.summary,
        "distance_miles": option.distance_miles,
        "duration_seconds": option.duration_seconds,
        "duration_hours": round(option.duration_seconds / 3600, 2),
        "arrival_eta": iso(departure + timedelta(seconds=option.duration_seconds)),
        "max_risk_level": level_json(ranked.max_risk_level),
        "average_risk": None if ranked.average_risk is None else round(ranked.average_risk, 3),
        "segment_miles": analysis.segment_miles,
        "geometry": [[round(lat, COORD_DECIMALS), round(lon, COORD_DECIMALS)] for lat, lon in option.coordinates],
        "checkpoints": [_checkpoint_json(i, r) for i, r in enumerate(analysis.checkpoints)],
        "heatmap": analysis.heatmap,
    }


def _name(route: RankedRoute, options: dict[int, osrm.RouteOption]) -> str:
    summary = options[route.route_id].summary
    return route_label(route.route_id) + (f" via {summary}" if summary else "")


def _reason(decision: RecommendationDecision) -> str:
    best, other = decision.recommended, decision.runner_up
    if decision.criterion == CRITERION_ONLY:
        return "it is the only eligible route."
    other_label = route_label(other.route_id)
    if decision.criterion == CRITERION_SEVERE:
        return f"fewest Severe miles ({best.severe_miles:.1f} mi vs {other.severe_miles:.1f} mi on {other_label})."
    if decision.criterion == CRITERION_HIGH:
        return (f"ties on Severe miles; fewest High miles "
                f"({best.high_miles:.1f} mi vs {other.high_miles:.1f} mi on {other_label}).")
    if decision.criterion == CRITERION_AVERAGE:
        return (f"ties on Severe and High miles; lowest average risk "
                f"({best.average_risk:.2f} vs {other.average_risk:.2f} on {other_label}).")
    if decision.criterion == CRITERION_TIME:
        return (f"ties on Severe miles, High miles and average risk; shortest travel time "
                f"({best.duration_seconds / 3600:.1f} h vs {other.duration_seconds / 3600:.1f} h on {other_label}).")
    return f"ties with {other_label} on every criterion; listed first by route order."


def _advisory(decision: RecommendationDecision, options: dict[int, osrm.RouteOption]) -> str:
    excluded = [f"{route_label(r.route_id)} (No Travel miles)" for r in decision.excluded_no_travel]
    excluded += [f"{route_label(r.route_id)} (no weather data)" for r in decision.excluded_unknown]
    suffix = f" Not eligible: {', '.join(excluded)}." if excluded else ""
    if decision.recommended is None:
        if decision.excluded_no_travel:
            return (
                "No Travel conditions affect every route for this departure time and load. "
                "Delay departure or reduce the load before dispatching."
            )
        return "Weather data is unavailable for every route, so no route can be recommended. Try again later."
    return f"{_name(decision.recommended, options)} is recommended: {_reason(decision)}{suffix}"


def _geocode_field(field: str, text: str) -> geocoding.Location:
    """Geocode one request field; a miss names that field so the UI can highlight it."""
    try:
        return geocoding.geocode(text)
    except LocationNotFound as exc:
        raise LocationNotFound(
            exc.message,
            {**exc.details, field: [exc.message]},
            log_context={**exc.log_context, "field": field},
        ) from exc


def plan_routes(request: PlanRequest) -> dict[str, Any]:
    origin = _geocode_field("origin", request.origin)
    destination = _geocode_field("destination", request.destination)
    options = osrm.fetch_routes(origin, destination)
    analyses = _analyze_routes(options, request)

    ranked = rank_routes(
        [
            RouteRiskInput(route_id=a.option.route_id, duration_seconds=a.option.duration_seconds,
                           segment_miles=a.segment_miles)
            for a in analyses.values()
        ]
    )
    routes = [_route_json(analyses[r.route_id], r, request.departure_datetime) for r in ranked]
    decision = explain_recommendation(ranked)
    recommended = None if decision.recommended is None else decision.recommended.route_id

    return {
        "request": {
            "origin": {"query": request.origin, "name": origin.name, "lat": origin.lat, "lon": origin.lon},
            "destination": {
                "query": request.destination, "name": destination.name,
                "lat": destination.lat, "lon": destination.lon,
            },
            "departure_datetime": iso(request.departure_datetime),
            "load_weight_lb": request.load_weight_lb,
            "sampling_interval_miles": request.sampling_interval_miles,
        },
        "recommended_route_id": recommended,
        "advisory": _advisory(decision, options={a.option.route_id: a.option for a in analyses.values()}),
        "risk_levels": [level_json(lvl) for lvl in RiskLevel],
        "routes": routes,
    }
