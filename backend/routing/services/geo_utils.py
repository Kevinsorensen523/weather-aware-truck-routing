"""Pure geometry helpers: Haversine distance, checkpoint sampling and ETAs.

Coordinates are ``(lat, lon)`` tuples in decimal degrees.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Sequence

EARTH_RADIUS_MILES = 3958.7613
ALLOWED_SAMPLING_INTERVALS_MILES: tuple[int, ...] = (10, 25, 50)
_EPSILON_MILES = 1e-6

LatLon = tuple[float, float]


@dataclass(frozen=True)
class Checkpoint:
    lat: float
    lon: float
    mile: float


@dataclass(frozen=True)
class TimedCheckpoint:
    lat: float
    lon: float
    mile: float
    eta: datetime


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def cumulative_miles(coords: Sequence[LatLon]) -> list[float]:
    if not coords:
        return []
    totals = [0.0]
    for (lat1, lon1), (lat2, lon2) in zip(coords, coords[1:]):
        totals.append(totals[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    return totals


def _interpolate(a: LatLon, b: LatLon, fraction: float) -> LatLon:
    return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)


def sample_checkpoints(coords: Sequence[LatLon], interval_miles: int) -> list[Checkpoint]:
    """Checkpoints at mile 0, every ``interval_miles`` along the line, and the destination."""
    if interval_miles not in ALLOWED_SAMPLING_INTERVALS_MILES:
        raise ValueError(
            f"interval_miles must be one of {ALLOWED_SAMPLING_INTERVALS_MILES}, got {interval_miles!r}"
        )
    if len(coords) < 2:
        raise ValueError("Route geometry needs at least two coordinates.")

    miles = cumulative_miles(coords)
    total = miles[-1]
    checkpoints = [Checkpoint(lat=coords[0][0], lon=coords[0][1], mile=0.0)]
    target = float(interval_miles)
    segment = 0
    while target < total - _EPSILON_MILES:
        while miles[segment + 1] < target:
            segment += 1
        seg_len = miles[segment + 1] - miles[segment]
        fraction = 0.0 if seg_len <= 0 else (target - miles[segment]) / seg_len
        lat, lon = _interpolate(coords[segment], coords[segment + 1], fraction)
        checkpoints.append(Checkpoint(lat=lat, lon=lon, mile=target))
        target += interval_miles
    checkpoints.append(Checkpoint(lat=coords[-1][0], lon=coords[-1][1], mile=total))
    return checkpoints


def point_at_mile(coords: Sequence[LatLon], mile: float) -> LatLon:
    """The point ``mile`` miles along the line (clamped to its ends)."""
    if not coords:
        raise ValueError("Route geometry is empty.")
    miles = cumulative_miles(coords)
    if mile <= 0 or len(coords) == 1:
        return coords[0]
    if mile >= miles[-1]:
        return coords[-1]
    index = bisect_right(miles, mile) - 1
    seg_len = miles[index + 1] - miles[index]
    fraction = 0.0 if seg_len <= 0 else (mile - miles[index]) / seg_len
    return _interpolate(coords[index], coords[index + 1], fraction)


def eta_at_mile(
    departure: datetime, mile: float, total_miles: float, total_duration_seconds: float
) -> datetime:
    """ETA assuming the route's average speed is constant (duration scales with distance)."""
    if departure.tzinfo is None:
        raise ValueError("departure must be timezone-aware")
    if total_miles <= 0:
        return departure
    fraction = min(max(mile / total_miles, 0.0), 1.0)
    return departure + timedelta(seconds=total_duration_seconds * fraction)


def attach_etas(
    checkpoints: Sequence[Checkpoint], departure: datetime, total_duration_seconds: float
) -> list[TimedCheckpoint]:
    total = checkpoints[-1].mile if checkpoints else 0.0
    return [
        TimedCheckpoint(
            lat=c.lat,
            lon=c.lon,
            mile=c.mile,
            eta=eta_at_mile(departure, c.mile, total, total_duration_seconds),
        )
        for c in checkpoints
    ]
