"""Trip timeline: when the truck reaches each mile, including driver rest stops.

The ETA at a mile is built from three pieces:

1. **Per-road speed.** OSRM reports a distance and duration for every step, so
   speed differs between city streets and interstates instead of one average.
2. **Truck speed cap.** The public OSRM server uses a car profile; any stretch
   faster than ``max_speed_mph`` (default 65 mph) is slowed to that speed.
3. **Hours of Service (optional).** FMCSA property-carrying rules, simplified:
   a 30-minute break after 8 hours of driving, and a 10-hour off-duty rest after
   11 hours of driving (which also resets the 8-hour break clock). The 14-hour
   on-duty window and the 60/70-hour weekly limits are not modeled.
4. **Driver-chosen rests (optional).** The driver may take a 10-hour rest at
   chosen miles, for example at a known truck stop or to let a storm pass. A
   chosen rest resets the same clocks; automatic stops still come first when a
   limit is reached before the chosen mile.

The timeline maps mile -> elapsed seconds since departure. During a stop the
mile stays the same while time advances; a checkpoint exactly at a stop gets
the arrival time (before the stop).
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from typing import Sequence

SECONDS_PER_HOUR = 3600.0
DEFAULT_MAX_SPEED_MPH = 65.0
BREAK_AFTER_DRIVING_SECONDS = 8 * SECONDS_PER_HOUR
BREAK_SECONDS = 30 * 60.0
REST_AFTER_DRIVING_SECONDS = 11 * SECONDS_PER_HOUR
REST_SECONDS = 10 * SECONDS_PER_HOUR
STOP_BREAK = "break"
STOP_REST = "rest"
_EPSILON = 1e-9


@dataclass(frozen=True)
class DriveSegment:
    """A stretch of road driven at constant speed (car-profile seconds from OSRM)."""

    from_mile: float
    to_mile: float
    seconds: float


@dataclass(frozen=True)
class RestStop:
    kind: str  # STOP_BREAK or STOP_REST
    mile: float
    starts_after_seconds: float  # elapsed since departure when the stop begins
    duration_seconds: float
    planned: bool = False  # chosen by the driver rather than forced by the HOS limits


@dataclass(frozen=True)
class Timeline:
    knots: tuple[tuple[float, float, float], ...]  # (mile, elapsed seconds, driving seconds)
    stops: tuple[RestStop, ...]
    speeds: tuple[tuple[float, float, float], ...]  # (from mile, to mile, truck mph)

    @property
    def total_seconds(self) -> float:
        return self.knots[-1][1]

    @property
    def driving_seconds(self) -> float:
        return self.knots[-1][2]

    def _locate(self, mile: float) -> tuple[float, float]:
        miles = [k[0] for k in self.knots]
        mile = min(max(mile, miles[0]), miles[-1])
        index = bisect_left(miles, mile - _EPSILON)
        if index == 0 or abs(miles[index] - mile) <= _EPSILON:
            # First knot at this mile: the arrival time, before any stop here.
            _, elapsed, driving = self.knots[index]
            return elapsed, driving
        m0, e0, d0 = self.knots[index - 1]
        m1, e1, d1 = self.knots[index]
        fraction = (mile - m0) / (m1 - m0)
        return e0 + (e1 - e0) * fraction, d0 + (d1 - d0) * fraction

    def elapsed_at(self, mile: float) -> float:
        """Seconds since departure when the truck reaches ``mile``."""
        return self._locate(mile)[0]

    def driving_at(self, mile: float) -> float:
        """Seconds spent driving (stops excluded) before reaching ``mile``."""
        return self._locate(mile)[1]

    def speed_at(self, mile: float) -> float:
        """Truck speed (mph) on the stretch that contains ``mile``."""
        for start, end, mph in self.speeds:
            if start - _EPSILON <= mile <= end + _EPSILON:
                return mph
        return self.speeds[-1][2] if self.speeds else 0.0


def segments_from_steps(
    steps: Sequence[tuple[float, float]], total_miles: float, fallback_seconds: float
) -> tuple[DriveSegment, ...]:
    """Turn OSRM step ``(miles, seconds)`` pairs into segments spanning ``total_miles``.

    Step distances come from OSRM and checkpoint miles from the geometry, so the
    step miles are scaled to agree. Without usable steps the whole route is one
    segment at the route's average speed.
    """
    if total_miles <= 0:
        return ()
    usable = [(miles, seconds) for miles, seconds in steps if miles > 0 and seconds >= 0]
    step_total = sum(miles for miles, _ in usable)
    if step_total <= 0:
        return (DriveSegment(0.0, total_miles, max(fallback_seconds, 0.0)),)
    scale = total_miles / step_total
    segments = []
    mile = 0.0
    for index, (miles, seconds) in enumerate(usable):
        end = total_miles if index == len(usable) - 1 else mile + miles * scale
        segments.append(DriveSegment(mile, end, seconds))
        mile = end
    return tuple(segments)


def _truck_seconds(segment: DriveSegment, max_speed_mph: float) -> float:
    miles = segment.to_mile - segment.from_mile
    minimum = miles / max_speed_mph * SECONDS_PER_HOUR if max_speed_mph > 0 else 0.0
    return max(segment.seconds, minimum)


@dataclass
class _Clock:
    """Mutable accumulator used only inside ``build_timeline``."""

    mile: float
    elapsed: float = 0.0
    driving: float = 0.0
    since_break: float = 0.0
    since_rest: float = 0.0


def _rest(clock: _Clock, planned: bool) -> RestStop:
    stop = RestStop(STOP_REST, clock.mile, clock.elapsed, REST_SECONDS, planned)
    clock.since_rest = clock.since_break = 0.0
    return stop


def _add_stop(clock: _Clock, stop: RestStop, stops: list[RestStop], knots: list[tuple[float, float, float]]) -> None:
    stops.append(stop)
    clock.elapsed += stop.duration_seconds
    knots.append((clock.mile, clock.elapsed, clock.driving))


def _take_stop(clock: _Clock, stops: list[RestStop], knots: list[tuple[float, float, float]]) -> None:
    if clock.since_rest >= REST_AFTER_DRIVING_SECONDS - _EPSILON:
        stop = _rest(clock, planned=False)
    elif clock.since_break >= BREAK_AFTER_DRIVING_SECONDS - _EPSILON:
        stop = RestStop(STOP_BREAK, clock.mile, clock.elapsed, BREAK_SECONDS)
        clock.since_break = 0.0
    else:
        return
    _add_stop(clock, stop, stops, knots)


def _usable_rest_miles(planned: Sequence[float], start: float, end: float) -> list[float]:
    """Chosen rest miles strictly inside the route, in driving order, without duplicates."""
    return sorted({m for m in planned if start + _EPSILON < m < end - _EPSILON})


def _step_seconds(clock: _Clock, remaining: float, rate: float, rest_breaks: bool, next_rest: float) -> float:
    """Drive until the segment ends, an HOS limit is reached or the next chosen rest mile."""
    step = remaining
    if rest_breaks:
        step = min(
            step,
            BREAK_AFTER_DRIVING_SECONDS - clock.since_break,
            REST_AFTER_DRIVING_SECONDS - clock.since_rest,
        )
    if rate > 0 and next_rest < float("inf"):
        step = min(step, max(next_rest - clock.mile, 0.0) / rate)
    return step


def build_timeline(
    segments: Sequence[DriveSegment],
    *,
    max_speed_mph: float = DEFAULT_MAX_SPEED_MPH,
    rest_breaks: bool = True,
    planned_rest_miles: Sequence[float] = (),
) -> Timeline:
    if not segments:
        return Timeline(knots=((0.0, 0.0, 0.0),), stops=(), speeds=())
    total_miles = segments[-1].to_mile
    clock = _Clock(mile=segments[0].from_mile)
    knots = [(clock.mile, 0.0, 0.0)]
    stops: list[RestStop] = []
    speeds = []
    pending = _usable_rest_miles(planned_rest_miles, clock.mile, total_miles)

    for segment in segments:
        seconds = _truck_seconds(segment, max_speed_mph)
        miles = segment.to_mile - segment.from_mile
        if seconds <= 0:
            continue
        speeds.append((segment.from_mile, segment.to_mile, round(miles / seconds * SECONDS_PER_HOUR, 1)))
        rate = miles / seconds  # miles per second
        remaining = seconds
        while remaining > _EPSILON:
            step = _step_seconds(clock, remaining, rate, rest_breaks, pending[0] if pending else float("inf"))
            remaining -= step
            clock.mile = segment.to_mile if remaining <= _EPSILON else clock.mile + rate * step
            clock.elapsed += step
            clock.driving += step
            clock.since_break += step
            clock.since_rest += step
            knots.append((clock.mile, clock.elapsed, clock.driving))
            if clock.mile >= total_miles - _EPSILON:
                continue
            if pending and clock.mile >= pending[0] - _EPSILON:
                # A chosen rest restarts both clocks, so it also covers a stop due here.
                pending.pop(0)
                _add_stop(clock, _rest(clock, planned=True), stops, knots)
            elif rest_breaks:
                _take_stop(clock, stops, knots)
    return Timeline(knots=tuple(knots), stops=tuple(stops), speeds=tuple(speeds))
