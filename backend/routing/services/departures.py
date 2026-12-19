"""Departure-time suggestion: would leaving later be safer?

The weather window fetched for a plan already covers every checkpoint for the
later departures checked here, so this adds no upstream calls. For each offset
the checkpoint ETAs shift by that many hours, every route is re-classified and
re-ranked with the same rules, and the best route per offset is compared.

Departures are compared by: eligible first (no No Travel miles, some known
risk), then fewest Severe miles, fewest High miles, lowest average risk, and
finally the earliest departure. A later time is suggested only when it is
strictly safer than the requested one.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from routing.services.risk_engine import RankedRoute, RouteRiskInput, rank_routes

DEPARTURE_OFFSETS_HOURS: tuple[int, ...] = (0, 3, 6, 12, 24)
MAX_OFFSET_HOURS = max(DEPARTURE_OFFSETS_HOURS)
_AVERAGE_DECIMALS = 6


@dataclass(frozen=True)
class DepartureOption:
    offset_hours: int
    best: RankedRoute
    no_travel_miles: float


# Given an offset in hours, return each route's risk input for that departure.
RiskInputsAt = Callable[[int], Sequence[RouteRiskInput]]


def safety_key(route: RankedRoute) -> tuple[int, float, float, float]:
    average = math.inf if route.average_risk is None else round(route.average_risk, _AVERAGE_DECIMALS)
    return (0 if route.is_eligible else 1, route.severe_miles, route.high_miles, average)


def evaluate_departures(risk_inputs_at: RiskInputsAt) -> tuple[DepartureOption, ...]:
    options = []
    for offset in DEPARTURE_OFFSETS_HOURS:
        inputs = risk_inputs_at(offset)
        best = rank_routes(inputs)[0]
        miles = next(r.segment_miles for r in inputs if r.route_id == best.route_id)
        options.append(DepartureOption(offset, best, float(miles.get("No Travel", 0.0))))
    return tuple(options)


def best_departure(options: Sequence[DepartureOption]) -> Optional[DepartureOption]:
    """The safest option; the earliest departure wins every tie."""
    if not options:
        return None
    return min(options, key=lambda o: (safety_key(o.best), o.offset_hours))


def _change(current: RankedRoute, best: RankedRoute) -> str:
    if not current.is_eligible:
        return "a route without No Travel miles becomes available"
    if best.severe_miles < current.severe_miles:
        return f"Severe miles drop from {current.severe_miles:.0f} to {best.severe_miles:.0f}"
    if best.high_miles < current.high_miles:
        return f"High miles drop from {current.high_miles:.0f} to {best.high_miles:.0f}"
    return f"average risk drops from {current.average_risk:.2f} to {best.average_risk:.2f}"


def departure_advice(options: Sequence[DepartureOption], label: Callable[[int], str]) -> str:
    best = best_departure(options)
    if best is None:
        return ""
    current = next(o for o in options if o.offset_hours == 0)
    if not best.best.is_eligible:
        return f"None of the departure times checked (up to +{MAX_OFFSET_HOURS} h) has an eligible route."
    if best.offset_hours == 0:
        later = ", ".join(f"+{o.offset_hours} h" for o in options if o.offset_hours)
        return f"Departing at the requested time is already the safest of the times checked ({later})."
    return (
        f"Leaving {best.offset_hours} h later is safer: {_change(current.best, best.best)} "
        f"(best route then: {label(best.best.route_id)})."
    )
