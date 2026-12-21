"""Wait or detour? Is waiting for a shorter route faster than the detour?

The recommendation is the safest route for the requested departure, and travel
time only breaks ties. When a short route is blocked by weather for a few hours,
that can pick a much longer detour. This module does not change the
recommendation. It looks for a warning to show next to it: another route that,
after waiting a few whole hours, carries no more weather risk (same comparison
as the ranking) and still arrives at least ``MIN_SAVED_SECONDS`` sooner.

Waits are checked hour by hour up to ``departures.MAX_OFFSET_HOURS``. The
weather window fetched for the plan already covers them, so this adds no
upstream calls.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from routing.services.departures import MAX_OFFSET_HOURS, RiskInputsAt, safety_key
from routing.services.risk_engine import RankedRoute, rank_routes

SECONDS_PER_HOUR = 3600
WAIT_HOURS: tuple[int, ...] = tuple(range(1, MAX_OFFSET_HOURS + 1))
MIN_SAVED_SECONDS = 1 * SECONDS_PER_HOUR
# A route is a long detour when it takes more than this times the fastest route's time.
LONG_DETOUR_RATIO = 1.25
_HALF_HOUR = 0.5


@dataclass(frozen=True)
class WaitOption:
    recommended: RankedRoute  # the route recommended for the requested departure
    route: RankedRoute  # the faster route, ranked for the later departure
    wait_hours: int
    arrival_seconds: float  # after the requested departure, wait included
    saved_seconds: float  # arrival time saved against the recommended route


def _candidates(recommended: RankedRoute, wait: int, ranked: Sequence[RankedRoute]) -> list[WaitOption]:
    found = []
    for route in ranked:
        if route.route_id == recommended.route_id or not route.is_eligible:
            continue
        if safety_key(route) > safety_key(recommended):
            continue
        arrival = wait * SECONDS_PER_HOUR + route.duration_seconds
        saved = recommended.duration_seconds - arrival
        if saved >= MIN_SAVED_SECONDS:
            found.append(WaitOption(recommended, route, wait, arrival, saved))
    return found


def find_wait_option(current: Sequence[RankedRoute], risk_inputs_at: RiskInputsAt) -> Optional[WaitOption]:
    """The wait that arrives earliest without more risk than the recommended route; ties take the shorter wait."""
    recommended = next((r for r in current if r.is_recommended), None)
    if recommended is None:
        return None
    options = [
        option
        for wait in WAIT_HOURS
        for option in _candidates(recommended, wait, rank_routes(risk_inputs_at(wait)))
    ]
    if not options:
        return None
    return min(options, key=lambda o: (o.arrival_seconds, o.wait_hours, o.route.route_id))


def hours_text(seconds: float) -> str:
    """Rounded to the nearest half hour: '3 h', '5.5 h'."""
    hours = round(seconds / SECONDS_PER_HOUR / _HALF_HOUR) * _HALF_HOUR
    return f"{hours:g} h"


def wait_message(option: WaitOption, label: Callable[[int], str]) -> str:
    return (
        f"{label(option.route.route_id)} arrives about {hours_text(option.saved_seconds)} sooner than "
        f"{label(option.recommended.route_id)} if you wait about {option.wait_hours} h before leaving, "
        "with no more weather risk."
    )


def extra_seconds(duration: float, durations: Sequence[float]) -> float:
    """Time over the fastest of ``durations``."""
    return max(duration - min(durations), 0.0)


def is_long_detour(duration: float, durations: Sequence[float]) -> bool:
    return duration > min(durations) * LONG_DETOUR_RATIO
