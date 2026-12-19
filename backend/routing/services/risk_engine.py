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
"""
from __future__ import annotations

import math
from dataclasses import dataclass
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
    is_recommended: bool
    max_risk_level: Optional[RiskLevel]
    ranking_key: tuple[float, ...]


def _miles(route: RouteRiskInput, level: RiskLevel) -> float:
    return float(route.segment_miles.get(level.label, 0.0))


def _ranking_key(route: RouteRiskInput) -> tuple[float, ...]:
    no_travel = _miles(route, RiskLevel.NO_TRAVEL)
    return (
        1.0 if no_travel > 0 else 0.0,
        no_travel,
        _miles(route, RiskLevel.SEVERE),
        # Missing weather could hide dangerous conditions: rank it above High.
        float(route.segment_miles.get(UNKNOWN_LABEL, 0.0)),
        _miles(route, RiskLevel.HIGH),
        _miles(route, RiskLevel.MODERATE),
        float(route.duration_seconds),
    )


def _max_level(route: RouteRiskInput) -> Optional[RiskLevel]:
    present = [lvl for lvl in RiskLevel if _miles(route, lvl) > 0]
    return max(present) if present else None


def rank_routes(routes: Sequence[RouteRiskInput]) -> tuple[RankedRoute, ...]:
    """Rank routes safest-first.

    Ordering (lexicographic): any No Travel miles (such routes always rank last),
    No Travel miles, Severe miles, Unknown miles (missing weather), High miles,
    Moderate miles, then duration. Rank 1 is recommended only when it has zero No Travel miles.
    """
    ordered = sorted(routes, key=lambda r: (_ranking_key(r), r.route_id))
    ranked = []
    for index, route in enumerate(ordered):
        travelable = _miles(route, RiskLevel.NO_TRAVEL) == 0
        ranked.append(
            RankedRoute(
                route_id=route.route_id,
                rank=index + 1,
                is_travelable=travelable,
                is_recommended=index == 0 and travelable,
                max_risk_level=_max_level(route),
                ranking_key=_ranking_key(route),
            )
        )
    return tuple(ranked)
