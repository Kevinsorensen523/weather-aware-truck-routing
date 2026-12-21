"""Orchestrates geocoding -> routing -> weather -> risk -> ranking.

This is the only module that combines services; views call ``plan_routes``.
"""
from __future__ import annotations

import math

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import partial
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence, TypeVar

from django.conf import settings

from routing.exceptions import LocationNotFound, TooManyCheckpoints
from routing.services import alerts, departures, geocoding, osrm, route_search, wait_advice, weather
from routing.services.geo_utils import (
    ALLOWED_SAMPLING_INTERVALS_MILES,
    TimedCheckpoint,
    point_at_mile,
    sample_checkpoints,
)
from routing.services.trip_timeline import Timeline, build_timeline, segments_from_steps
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

HEATMAP_HOURS = 48  # minimum forecast window shown on the map
HEATMAP_MAX_HOURS = 120
HEATMAP_STEP_HOURS = 6


def heatmap_hours(trip_hours: float) -> int:
    """Forecast hours for the map: at least 48, enough to reach the longest arrival, at most 120."""
    needed = math.ceil(max(trip_hours, 0) / HEATMAP_STEP_HOURS) * HEATMAP_STEP_HOURS
    return min(HEATMAP_MAX_HOURS, max(HEATMAP_HOURS, needed))
HEATMAP_MAX_POINTS = 30
COORD_DECIMALS = 5
SECONDS_PER_HOUR = 3600
T = TypeVar("T")


@dataclass(frozen=True)
class RestPlan:
    """10-hour rests the driver chose on one route (miles from the origin)."""

    route_id: int
    rest_miles: tuple[float, ...]

    def miles_for(self, route_id: int) -> tuple[float, ...]:
        return self.rest_miles if route_id == self.route_id else ()


@dataclass(frozen=True)
class PlanRequest:
    origin: str
    destination: str
    departure_datetime: datetime
    load_weight_lb: float
    sampling_interval_miles: int
    rest_breaks: bool = True
    rest_plan: Optional[RestPlan] = None

    @classmethod
    def from_validated(cls, data: dict[str, Any]) -> "PlanRequest":
        plan = data.get("rest_plan")
        rest_plan = None if plan is None else RestPlan(int(plan["route_id"]), tuple(plan["rest_miles"]))
        return cls(**{**data, "rest_plan": rest_plan})


@dataclass(frozen=True)
class SampledRoute:
    """A route option with its checkpoints timed by the trip timeline."""

    option: osrm.RouteOption
    timeline: Timeline
    roads: tuple[osrm.RoadSegment, ...]  # mile ranges scaled to geometry miles
    checkpoints: tuple[TimedCheckpoint, ...]

    @property
    def total_miles(self) -> float:
        return self.checkpoints[-1].mile


@dataclass(frozen=True)
class CheckpointResult:
    checkpoint: TimedCheckpoint
    sample: Optional[weather.WeatherSample]
    risk: CheckpointRisk


@dataclass(frozen=True)
class RouteAnalysis:
    sampled: SampledRoute
    series: tuple[weather.HourlySeries, ...]
    checkpoints: tuple[CheckpointResult, ...]
    segment_miles: dict[str, float]
    heatmap: dict[str, Any]

    @property
    def option(self) -> osrm.RouteOption:
        return self.sampled.option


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
    span_hours: int = HEATMAP_HOURS,
) -> dict[str, Any]:
    hours = [start + timedelta(hours=h) for h in range(span_hours + 1)]
    indices = downsample(list(range(len(timed))), HEATMAP_MAX_POINTS)
    risk_rows = []
    for idx in indices:
        row = [_classify_sample(series[idx].at(hour), load_lb).overall for hour in hours]
        risk_rows.append([None if lvl is None else int(lvl) for lvl in row])
    return {
        "hour_offsets": list(range(span_hours + 1)),
        "hours": [iso(h) for h in hours],
        "points": [
            {"lat": round(timed[i].lat, COORD_DECIMALS), "lon": round(timed[i].lon, COORD_DECIMALS),
             "mile": round(timed[i].mile, 1)}
            for i in indices
        ],
        "risk": risk_rows,
    }


def _scale_roads(option: osrm.RouteOption, total_miles: float) -> tuple[osrm.RoadSegment, ...]:
    """OSRM step miles -> geometry miles, so road ranges line up with checkpoint miles."""
    scale = total_miles / option.distance_miles if option.distance_miles > 0 else 1.0
    return tuple(
        replace(r, from_mile=round(r.from_mile * scale, 1), to_mile=round(r.to_mile * scale, 1))
        for r in option.roads
    )


MAIN_ROADS_IN_SUMMARY = 2


def main_roads_summary(roads: Sequence[osrm.RoadSegment], fallback: str) -> str:
    """The longest roads, in driving order, e.g. 'I-80 · I-84'."""
    longest = sorted(roads, key=lambda r: r.to_mile - r.from_mile, reverse=True)[:MAIN_ROADS_IN_SUMMARY]
    names = list(dict.fromkeys(r.road for r in sorted(longest, key=lambda r: r.from_mile)))
    return " · ".join(names) if names else fallback


def road_at(roads: Sequence[osrm.RoadSegment], mile: float) -> str:
    for road in roads:
        if road.from_mile <= mile <= road.to_mile:
            return road.road
    return ""


def _sample_route(option: osrm.RouteOption, request: PlanRequest) -> SampledRoute:
    points = sample_checkpoints(option.coordinates, request.sampling_interval_miles)
    total = points[-1].mile
    timeline = build_timeline(
        segments_from_steps(option.step_times, total, option.duration_seconds),
        max_speed_mph=settings.ROUTING_SERVICES["TRUCK_MAX_SPEED_MPH"],
        rest_breaks=request.rest_breaks,
        planned_rest_miles=() if request.rest_plan is None else request.rest_plan.miles_for(option.route_id),
    )
    timed = tuple(
        TimedCheckpoint(
            lat=c.lat, lon=c.lon, mile=c.mile,
            eta=request.departure_datetime + timedelta(seconds=timeline.elapsed_at(c.mile)),
        )
        for c in points
    )
    return SampledRoute(option, timeline, _scale_roads(option, total), timed)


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


def _classify_route(
    timed: Sequence[TimedCheckpoint],
    series: Sequence[weather.HourlySeries],
    load_lb: float,
    shift: timedelta = timedelta(0),
) -> tuple[CheckpointResult, ...]:
    """Classify each checkpoint at its ETA (plus ``shift`` for a later departure)."""
    results = []
    for checkpoint, point_series in zip(timed, series):
        sample = point_series.at(checkpoint.eta + shift)
        results.append(CheckpointResult(checkpoint, sample, _classify_sample(sample, load_lb)))
    return tuple(results)


def _segment_miles(results: Sequence[CheckpointResult]) -> dict[str, float]:
    return aggregate_segment_miles([(r.checkpoint.mile, r.risk.overall) for r in results])


def _analyze_route(
    sampled: SampledRoute,
    series: Sequence[weather.HourlySeries],
    window_start: datetime,
    request: PlanRequest,
    span_hours: int = HEATMAP_HOURS,
) -> RouteAnalysis:
    results = _classify_route(sampled.checkpoints, series, request.load_weight_lb)
    return RouteAnalysis(
        sampled=sampled,
        series=tuple(series),
        checkpoints=results,
        segment_miles=_segment_miles(results),
        heatmap=_build_heatmap(sampled.checkpoints, series, window_start, request.load_weight_lb, span_hours),
    )


def _analyze_routes(sampled_routes: Sequence[SampledRoute], request: PlanRequest) -> dict[int, RouteAnalysis]:
    """Fetch weather for every checkpoint in one parallel call, then classify each route.

    The window also covers the later departures checked by ``departures``.
    """
    window_start = weather.floor_hour(request.departure_datetime)
    last_eta = max(s.checkpoints[-1].eta for s in sampled_routes)
    # Every route shares one map timeline, long enough for the slowest arrival.
    span_hours = heatmap_hours((last_eta - window_start).total_seconds() / 3600)
    window_end = max(
        window_start + timedelta(hours=span_hours),
        last_eta + timedelta(hours=departures.MAX_OFFSET_HOURS + 1),
    )
    points = [(c.lat, c.lon) for s in sampled_routes for c in s.checkpoints]
    all_series = weather.fetch_hourly_forecasts(points, window_start, window_end)

    analyses: dict[int, RouteAnalysis] = {}
    offset = 0
    for sampled in sampled_routes:
        count = len(sampled.checkpoints)
        series = all_series[offset : offset + count]
        offset += count
        analyses[sampled.option.route_id] = _analyze_route(sampled, series, window_start, request, span_hours)
    return analyses


def _risk_inputs(analyses: Sequence[RouteAnalysis], request: PlanRequest, offset_hours: int = 0) -> list[RouteRiskInput]:
    shift = timedelta(hours=offset_hours)
    inputs = []
    for a in analyses:
        miles = a.segment_miles if not offset_hours else _segment_miles(
            _classify_route(a.sampled.checkpoints, a.series, request.load_weight_lb, shift)
        )
        inputs.append(
            RouteRiskInput(route_id=a.option.route_id, duration_seconds=a.sampled.timeline.total_seconds,
                           segment_miles=miles)
        )
    return inputs


def _forecast_offset_minutes(sample: Optional[weather.WeatherSample], eta: datetime) -> Optional[int]:
    """Minutes between the forecast hour used and the ETA (within +/-30)."""
    if sample is None:
        return None
    return round((sample.forecast_time - eta).total_seconds() / 60)


def _checkpoint_json(index: int, result: CheckpointResult, sampled: SampledRoute, departure: datetime) -> dict[str, Any]:
    c, sample, risk = result.checkpoint, result.sample, result.risk
    timeline = sampled.timeline
    return {
        "index": index,
        "lat": round(c.lat, COORD_DECIMALS),
        "lon": round(c.lon, COORD_DECIMALS),
        "mile": round(c.mile, 1),
        "eta": iso(c.eta),
        "road": road_at(sampled.roads, c.mile),
        "speed_mph": timeline.speed_at(c.mile),
        "driving_hours": round(timeline.driving_at(c.mile) / SECONDS_PER_HOUR, 2),
        "elapsed_hours": round((c.eta - departure).total_seconds() / SECONDS_PER_HOUR, 2),
        "weather": {
            "wind_mph": None if sample is None else sample.wind_mph,
            "rain_in_hr": None if sample is None else sample.rain_in_hr,
            "snow_in_hr": None if sample is None else sample.snow_in_hr,
            # Supplementary only: gusts never change the risk level or ranking.
            "gust_mph": None if sample is None else sample.gust_mph,
            "forecast_time": None if sample is None else iso(sample.forecast_time),
            "forecast_offset_minutes": _forecast_offset_minutes(sample, c.eta),
        },
        "risk": {
            "overall": level_json(risk.overall),
            "wind": level_json(risk.wind),
            "rain": level_json(risk.rain),
            "snow": level_json(risk.snow),
            "drivers": list(risk.drivers),
        },
    }


def _road_json(road: osrm.RoadSegment) -> dict[str, Any]:
    return {
        "road": road.road,
        "names": list(road.names),
        "from_mile": road.from_mile,
        "to_mile": road.to_mile,
        "miles": round(road.to_mile - road.from_mile, 1),
    }


def _rest_stops_json(sampled: SampledRoute, departure: datetime) -> list[dict[str, Any]]:
    stops = []
    for stop in sampled.timeline.stops:
        lat, lon = point_at_mile(sampled.option.coordinates, stop.mile)
        starts = departure + timedelta(seconds=stop.starts_after_seconds)
        stops.append({
            "kind": stop.kind,
            "mile": round(stop.mile, 1),
            "lat": round(lat, COORD_DECIMALS),
            "lon": round(lon, COORD_DECIMALS),
            "road": road_at(sampled.roads, stop.mile),
            "starts": iso(starts),
            "ends": iso(starts + timedelta(seconds=stop.duration_seconds)),
            "duration_hours": round(stop.duration_seconds / SECONDS_PER_HOUR, 2),
            "planned": stop.planned,
        })
    return stops


def _alert_json(item: alerts.RouteAlert) -> dict[str, Any]:
    a = item.alert
    return {
        "id": a.alert_id, "event": a.event, "severity": a.severity, "headline": a.headline,
        "area": a.area, "starts": a.starts, "ends": a.ends,
        "from_mile": item.from_mile, "to_mile": item.to_mile,
    }


def _route_json(
    analysis: RouteAnalysis, ranked: RankedRoute, departure: datetime, route_alerts: Sequence[alerts.RouteAlert],
    durations: Sequence[float],
) -> dict[str, Any]:
    option, sampled = analysis.option, analysis.sampled
    timeline = sampled.timeline
    return {
        "route_id": option.route_id,
        "label": route_label(option.route_id),
        "rank": ranked.rank,
        "is_recommended": ranked.is_recommended,
        "is_travelable": ranked.is_travelable,
        "summary": main_roads_summary(sampled.roads, option.summary),
        "distance_miles": option.distance_miles,
        # Door-to-door trip time at truck speed, including any rest stops.
        "duration_seconds": round(timeline.total_seconds),
        "duration_hours": round(timeline.total_seconds / SECONDS_PER_HOUR, 2),
        "driving_hours": round(timeline.driving_seconds / SECONDS_PER_HOUR, 2),
        "osrm_duration_hours": round(option.duration_seconds / SECONDS_PER_HOUR, 2),
        # Against the fastest of the three routes (rest stops included).
        "extra_hours_vs_fastest": round(
            wait_advice.extra_seconds(timeline.total_seconds, durations) / SECONDS_PER_HOUR, 2
        ),
        "is_long_detour": wait_advice.is_long_detour(timeline.total_seconds, durations),
        "arrival_eta": iso(departure + timedelta(seconds=timeline.total_seconds)),
        "max_risk_level": level_json(ranked.max_risk_level),
        "average_risk": None if ranked.average_risk is None else round(ranked.average_risk, 3),
        "segment_miles": analysis.segment_miles,
        "geometry": [[round(lat, COORD_DECIMALS), round(lon, COORD_DECIMALS)] for lat, lon in option.coordinates],
        "checkpoints": [_checkpoint_json(i, r, sampled, departure) for i, r in enumerate(analysis.checkpoints)],
        "roads": [_road_json(r) for r in sampled.roads],
        "rest_stops": _rest_stops_json(sampled, departure),
        "alerts": [_alert_json(a) for a in route_alerts],
        "heatmap": analysis.heatmap,
    }


def _name(route: RankedRoute, options: dict[int, osrm.RouteOption]) -> str:
    option = options[route.route_id]
    summary = main_roads_summary(option.roads, option.summary)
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


def _departure_json(
    options: Sequence[departures.DepartureOption], departure: datetime
) -> list[dict[str, Any]]:
    best = departures.best_departure(options)
    return [
        {
            "offset_hours": o.offset_hours,
            "departure_datetime": iso(departure + timedelta(hours=o.offset_hours)),
            "route_id": o.best.route_id,
            "label": route_label(o.best.route_id),
            "is_eligible": o.best.is_eligible,
            "is_best": best is not None and o.offset_hours == best.offset_hours,
            "max_risk_level": level_json(o.best.max_risk_level),
            "average_risk": None if o.best.average_risk is None else round(o.best.average_risk, 3),
            "severe_miles": round(o.best.severe_miles, 1),
            "high_miles": round(o.best.high_miles, 1),
            "no_travel_miles": round(o.no_travel_miles, 1),
            "arrival_eta": iso(departure + timedelta(hours=o.offset_hours, seconds=o.best.duration_seconds)),
        }
        for o in options
    ]


def _wait_json(option: Optional[wait_advice.WaitOption], departure: datetime) -> Optional[dict[str, Any]]:
    if option is None:
        return None
    route = option.route
    return {
        "route_id": route.route_id,
        "label": route_label(route.route_id),
        "wait_hours": option.wait_hours,
        "departure_datetime": iso(departure + timedelta(hours=option.wait_hours)),
        "arrival_eta": iso(departure + timedelta(seconds=option.arrival_seconds)),
        "saves_hours": round(option.saved_seconds / SECONDS_PER_HOUR, 2),
        "max_risk_level": level_json(route.max_risk_level),
        "average_risk": None if route.average_risk is None else round(route.average_risk, 3),
        "severe_miles": round(route.severe_miles, 1),
        "high_miles": round(route.high_miles, 1),
        "message": wait_advice.wait_message(option, route_label),
    }


def _rest_plan_json(plan: Optional[RestPlan]) -> Optional[dict[str, Any]]:
    return None if plan is None else {"route_id": plan.route_id, "rest_miles": list(plan.rest_miles)}


def _plan_weather_and_alerts(
    sampled: Sequence[SampledRoute], request: PlanRequest
) -> tuple[dict[int, RouteAnalysis], alerts.AlertsResult]:
    """Weather (required) and NWS alerts (optional) are fetched at the same time."""
    stops = [[(c.mile, c.lat, c.lon) for c in s.checkpoints] for s in sampled]
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="plan-alerts") as pool:
        pending_alerts = pool.submit(alerts.fetch_route_alerts, stops)
        analyses = _analyze_routes(sampled, request)
        return analyses, pending_alerts.result()


def plan_routes(request: PlanRequest) -> dict[str, Any]:
    origin = _geocode_field("origin", request.origin)
    destination = _geocode_field("destination", request.destination)
    options = route_search.find_three_routes(origin, destination)
    sampled = [_sample_route(option, request) for option in options]
    _check_checkpoint_cap(options, [len(s.checkpoints) for s in sampled], request.sampling_interval_miles)
    analyses, alerts_result = _plan_weather_and_alerts(sampled, request)
    alerts_by_route = {s.option.route_id: found for s, found in zip(sampled, alerts_result.by_route)}

    ordered = list(analyses.values())
    ranked = rank_routes(_risk_inputs(ordered, request))
    durations = [a.sampled.timeline.total_seconds for a in ordered]
    routes = [
        _route_json(analyses[r.route_id], r, request.departure_datetime, alerts_by_route[r.route_id], durations)
        for r in ranked
    ]
    risk_inputs_at = partial(_risk_inputs, ordered, request)
    departure_options = departures.evaluate_departures(risk_inputs_at)
    wait_option = wait_advice.find_wait_option(ranked, risk_inputs_at)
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
            "rest_breaks": request.rest_breaks,
            "rest_plan": _rest_plan_json(request.rest_plan),
        },
        "recommended_route_id": recommended,
        "advisory": _advisory(decision, options={a.option.route_id: a.option for a in analyses.values()}),
        "risk_levels": [level_json(lvl) for lvl in RiskLevel],
        "departure_options": _departure_json(departure_options, request.departure_datetime),
        "departure_advice": departures.departure_advice(departure_options, route_label),
        # Shown next to the recommendation; it never changes it.
        "wait_option": _wait_json(wait_option, request.departure_datetime),
        "alerts_status": alerts_result.status,
        "timing_model": {
            "truck_max_speed_mph": settings.ROUTING_SERVICES["TRUCK_MAX_SPEED_MPH"],
            "rest_breaks": request.rest_breaks,
        },
        "routes": routes,
    }
