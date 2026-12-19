"""Pure risk-classification functions (no I/O, no Django).

Implements the exact Spotter AI rules:

* Risk levels (lowest -> highest): Low (0), Moderate (1), High (2), Severe (3), No Travel (4).
* Per-condition thresholds (lower bound inclusive, upper bound exclusive, except
  where a rule says "> x" for the top band, which makes ``x`` itself the band below):

  ============  =========  ===========  ===========  ===========  ==========
  Condition     Low        Moderate     High         Severe       No Travel
  ============  =========  ===========  ===========  ===========  ==========
  Wind (mph)    < 25       25 - 34      35 - 44      45 - 54      >= 55
  Rain (in/hr)  < 0.10     0.10 - 0.25  0.25 - 0.50  0.50 - 1.00  > 1.00
  Snow (in/hr)  < 0.5      0.5 - 1.0    1.0 - 2.0    2.0 - 3.0    > 3.0
  ============  =========  ===========  ===========  ===========  ==========

* Load-weight override (applied to wind only, can only raise the level):
  wind >= 55 -> No Travel (any load); 45-54 and load > 30,000 lb -> No Travel;
  35-44 and load > 40,000 lb -> Severe.
* Checkpoint overall risk = highest of wind (with load rule), rain and snow.
* Segment risk = worse of its two endpoints; ranking: see ``rank_routes``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import IntEnum
from typing import Mapping, Optional, Sequence

UNKNOWN_LABEL = "Unknown"


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _LABELS[self]


_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}

SEGMENT_LABELS: tuple[str, ...] = tuple(_LABELS[lvl] for lvl in RiskLevel) + (UNKNOWN_LABEL,)

# Wind thresholds (mph): lower bounds, inclusive.
WIND_MODERATE_MPH = 25.0
WIND_HIGH_MPH = 35.0
WIND_SEVERE_MPH = 45.0
WIND_NO_TRAVEL_MPH = 55.0

# Rain thresholds (in/hr). Severe includes 1.00; No Travel is strictly > 1.00.
RAIN_MODERATE_IN_HR = 0.10
RAIN_HIGH_IN_HR = 0.25
RAIN_SEVERE_IN_HR = 0.50
RAIN_NO_TRAVEL_ABOVE_IN_HR = 1.00

# Snow thresholds (in/hr). Severe includes 3.0; No Travel is strictly > 3.0.
SNOW_MODERATE_IN_HR = 0.5
SNOW_HIGH_IN_HR = 1.0
SNOW_SEVERE_IN_HR = 2.0
SNOW_NO_TRAVEL_ABOVE_IN_HR = 3.0

# Load-weight override thresholds (lb), strictly greater than.
LOAD_NO_TRAVEL_ABOVE_LB = 30_000
LOAD_SEVERE_ABOVE_LB = 40_000


def _validate(value: float, name: str) -> float:
    if value is None or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number, got {value!r}")
    return float(value)


def classify_wind(mph: float) -> RiskLevel:
    mph = _validate(mph, "wind_mph")
    if mph >= WIND_NO_TRAVEL_MPH:
        return RiskLevel.NO_TRAVEL
    if mph >= WIND_SEVERE_MPH:
        return RiskLevel.SEVERE
    if mph >= WIND_HIGH_MPH:
        return RiskLevel.HIGH
    if mph >= WIND_MODERATE_MPH:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_rain(in_hr: float) -> RiskLevel:
    in_hr = _validate(in_hr, "rain_in_hr")
    if in_hr > RAIN_NO_TRAVEL_ABOVE_IN_HR:
        return RiskLevel.NO_TRAVEL
    if in_hr >= RAIN_SEVERE_IN_HR:
        return RiskLevel.SEVERE
    if in_hr >= RAIN_HIGH_IN_HR:
        return RiskLevel.HIGH
    if in_hr >= RAIN_MODERATE_IN_HR:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(in_hr: float) -> RiskLevel:
    in_hr = _validate(in_hr, "snow_in_hr")
    if in_hr > SNOW_NO_TRAVEL_ABOVE_IN_HR:
        return RiskLevel.NO_TRAVEL
    if in_hr >= SNOW_SEVERE_IN_HR:
        return RiskLevel.SEVERE
    if in_hr >= SNOW_HIGH_IN_HR:
        return RiskLevel.HIGH
    if in_hr >= SNOW_MODERATE_IN_HR:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def apply_load_override(wind_mph: float, load_weight_lb: float) -> RiskLevel:
    """Wind risk with the load-weight override applied (never lowers the level)."""
    load = _validate(load_weight_lb, "load_weight_lb")
    base = classify_wind(wind_mph)
    if base is RiskLevel.SEVERE and load > LOAD_NO_TRAVEL_ABOVE_LB:
        return RiskLevel.NO_TRAVEL
    if base is RiskLevel.HIGH and load > LOAD_SEVERE_ABOVE_LB:
        return RiskLevel.SEVERE
    return base


@dataclass(frozen=True)
class CheckpointRisk:
    overall: Optional[RiskLevel]
    wind: Optional[RiskLevel]
    rain: Optional[RiskLevel]
    snow: Optional[RiskLevel]
    drivers: tuple[str, ...]


def classify_checkpoint(
    wind_mph: Optional[float],
    rain_in_hr: Optional[float],
    snow_in_hr: Optional[float],
    load_weight_lb: float,
) -> CheckpointRisk:
    """Overall risk = highest of wind (load rule applied), rain and snow.

    A ``None`` measurement means "not available" and is skipped. When every
    measurement is missing the overall risk is ``None`` (unknown).
    """
    levels = {
        "wind": None if wind_mph is None else apply_load_override(wind_mph, load_weight_lb),
        "rain": None if rain_in_hr is None else classify_rain(rain_in_hr),
        "snow": None if snow_in_hr is None else classify_snow(snow_in_hr),
    }
    known = [lvl for lvl in levels.values() if lvl is not None]
    overall = max(known) if known else None
    drivers = tuple(
        name
        for name, lvl in levels.items()
        if overall is not None and overall > RiskLevel.LOW and lvl == overall
    )
    return CheckpointRisk(overall=overall, drivers=drivers, **levels)


def _segment_level(a: Optional[RiskLevel], b: Optional[RiskLevel]) -> Optional[RiskLevel]:
    known = [lvl for lvl in (a, b) if lvl is not None]
    return max(known) if known else None


def aggregate_segment_miles(
    points: Sequence[tuple[float, Optional[RiskLevel]]],
) -> dict[str, float]:
    """Miles driven at each risk level.

    Each segment between two consecutive checkpoints is assigned the *worse*
    (higher) risk of its two endpoints - a conservative choice for safety.
    Segments where both endpoints are unknown are counted as ``Unknown``.
    """
    totals = {label: 0.0 for label in SEGMENT_LABELS}
    ordered = sorted(points, key=lambda p: p[0])
    for (start_mile, start_lvl), (end_mile, end_lvl) in zip(ordered, ordered[1:]):
        level = _segment_level(start_lvl, end_lvl)
        label = UNKNOWN_LABEL if level is None else level.label
        totals[label] += end_mile - start_mile
    return {label: round(miles, 2) for label, miles in totals.items()}


@dataclass(frozen=True)
class RouteRiskInput:
    route_id: int
    duration_seconds: float
    segment_miles: Mapping[str, float]


@dataclass(frozen=True)
class RankedRoute:
    route_id: int
    rank: int
    is_travelable: bool
    is_eligible: bool
    is_recommended: bool
    max_risk_level: Optional[RiskLevel]
    average_risk: Optional[float]
    severe_miles: float
    high_miles: float
    duration_seconds: float


# Criteria names, in the order they are compared (see ``rank_routes``).
CRITERION_SEVERE = "severe_miles"
CRITERION_HIGH = "high_miles"
CRITERION_AVERAGE = "average_risk"
CRITERION_TIME = "travel_time"
CRITERION_ONLY = "only_eligible"
CRITERION_TIE = "tie"
_AVERAGE_PRECISION = 6  # decimals used when comparing averages, to avoid float noise


def _miles(segment_miles: Mapping[str, float], level: RiskLevel) -> float:
    return float(segment_miles.get(level.label, 0.0))


def average_risk(segment_miles: Mapping[str, float]) -> Optional[float]:
    """Distance-weighted mean risk on the 0-4 scale; Unknown miles are excluded.

    Returns ``None`` when no miles have a known risk level.
    """
    known = sum(_miles(segment_miles, lvl) for lvl in RiskLevel)
    if known <= 0:
        return None
    weighted = sum(int(lvl) * _miles(segment_miles, lvl) for lvl in RiskLevel)
    return round(weighted / known, _AVERAGE_PRECISION)


def _max_level(segment_miles: Mapping[str, float]) -> Optional[RiskLevel]:
    present = [lvl for lvl in RiskLevel if _miles(segment_miles, lvl) > 0]
    return max(present) if present else None


def _comparison_key(route: RankedRoute) -> tuple[float, float, float, float]:
    avg = math.inf if route.average_risk is None else route.average_risk
    return (route.severe_miles, route.high_miles, avg, route.duration_seconds)


def _sort_key(route: RankedRoute) -> tuple:
    # Eligible routes first; ineligible ones after, worst No Travel exposure last.
    no_travel_group = 0 if route.is_eligible else (1 if route.is_travelable else 2)
    return (no_travel_group, _comparison_key(route), route.route_id)


def rank_routes(routes: Sequence[RouteRiskInput]) -> tuple[RankedRoute, ...]:
    """Rank routes safest-first.

    A route is *eligible* for recommendation when it has zero No Travel miles and
    at least one mile with a known risk level. Eligible routes are compared by,
    in order (each criterion only breaks ties in the previous ones):

    1. fewest Severe miles, 2. fewest High miles,
    3. lowest distance-weighted average risk, 4. shortest travel time.

    Ineligible routes follow: entirely-unknown routes, then routes with No Travel
    miles. Rank 1 is recommended only when it is eligible.
    """
    unranked = []
    for route in routes:
        travelable = _miles(route.segment_miles, RiskLevel.NO_TRAVEL) == 0
        avg = average_risk(route.segment_miles)
        unranked.append(
            RankedRoute(
                route_id=route.route_id,
                rank=0,
                is_travelable=travelable,
                is_eligible=travelable and avg is not None,
                is_recommended=False,
                max_risk_level=_max_level(route.segment_miles),
                average_risk=avg,
                severe_miles=_miles(route.segment_miles, RiskLevel.SEVERE),
                high_miles=_miles(route.segment_miles, RiskLevel.HIGH),
                duration_seconds=float(route.duration_seconds),
            )
        )
    ordered = sorted(unranked, key=_sort_key)
    return tuple(
        replace(route, rank=index + 1, is_recommended=index == 0 and route.is_eligible)
        for index, route in enumerate(ordered)
    )


@dataclass(frozen=True)
class RecommendationDecision:
    recommended: Optional[RankedRoute]
    runner_up: Optional[RankedRoute]
    criterion: Optional[str]
    excluded_no_travel: tuple[RankedRoute, ...]
    excluded_unknown: tuple[RankedRoute, ...]


def _deciding_criterion(best: RankedRoute, other: RankedRoute) -> str:
    names = (CRITERION_SEVERE, CRITERION_HIGH, CRITERION_AVERAGE, CRITERION_TIME)
    for name, a, b in zip(names, _comparison_key(best), _comparison_key(other)):
        if a != b:
            return name
    return CRITERION_TIE


def explain_recommendation(ranked: Sequence[RankedRoute]) -> RecommendationDecision:
    """Which criterion separated the recommended route from the next eligible one."""
    eligible = [r for r in ranked if r.is_eligible]
    best = eligible[0] if eligible else None
    runner_up = eligible[1] if len(eligible) > 1 else None
    if best is None:
        criterion = None
    elif runner_up is None:
        criterion = CRITERION_ONLY
    else:
        criterion = _deciding_criterion(best, runner_up)
    return RecommendationDecision(
        recommended=best,
        runner_up=runner_up,
        criterion=criterion,
        excluded_no_travel=tuple(r for r in ranked if not r.is_travelable),
        excluded_unknown=tuple(r for r in ranked if r.is_travelable and not r.is_eligible),
    )
