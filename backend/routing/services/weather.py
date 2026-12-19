"""Hourly weather from Open-Meteo for many points, with caching and timeouts.

Units requested: wind in mph (``wind_speed_10m``), precipitation in inches.
Rain (in/hr) = ``rain`` + ``showers``; snow (in/hr) = ``snowfall``. Gusts
(``wind_gusts_10m``, mph) are supplementary: shown to drivers, never used for risk. Open-Meteo
hourly values are totals for the preceding hour, i.e. already per-hour rates.
"""
from __future__ import annotations

from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from django.conf import settings

from routing.exceptions import UpstreamUnavailable
from routing.services.geo_utils import LatLon
from routing.services.http import get_json, service_url

MAX_POINTS_PER_REQUEST = 50
WEATHER_CACHE_TTL_SECONDS = 30 * 60
COORD_PRECISION = 3  # ~110 m; improves cache hits without losing forecast resolution
HOURLY_FIELDS = ("wind_speed_10m", "rain", "showers", "snowfall", "wind_gusts_10m")
_TIME_FORMAT = "%Y-%m-%dT%H:%M"
_HALF_HOUR = timedelta(minutes=30)


@dataclass(frozen=True)
class WeatherSample:
    forecast_time: datetime
    wind_mph: Optional[float]
    rain_in_hr: Optional[float]
    snow_in_hr: Optional[float]
    gust_mph: Optional[float] = None  # supplementary; not part of the risk rules


@dataclass(frozen=True)
class HourlySeries:
    times: tuple[datetime, ...]
    wind_mph: tuple[Optional[float], ...]
    rain_in_hr: tuple[Optional[float], ...]
    snow_in_hr: tuple[Optional[float], ...]
    gust_mph: tuple[Optional[float], ...] = ()

    def sample(self, index: int) -> WeatherSample:
        return WeatherSample(
            forecast_time=self.times[index],
            wind_mph=self.wind_mph[index],
            rain_in_hr=self.rain_in_hr[index],
            snow_in_hr=self.snow_in_hr[index],
            gust_mph=self.gust_mph[index] if index < len(self.gust_mph) else None,
        )

    def at(self, when: datetime) -> Optional[WeatherSample]:
        """Forecast for the hour nearest to ``when`` (None when outside the series)."""
        if not self.times:
            return None
        target = (when + _HALF_HOUR).replace(minute=0, second=0, microsecond=0)
        index = bisect_left(self.times, target)
        if index >= len(self.times) or self.times[index] != target:
            return None
        return self.sample(index)


def floor_hour(when: datetime) -> datetime:
    return when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _sum_optional(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None and b is None:
        return None
    return float(a or 0.0) + float(b or 0.0)


def _parse_series(body: dict) -> HourlySeries:
    hourly = body["hourly"]
    times = tuple(
        datetime.strptime(t, _TIME_FORMAT).replace(tzinfo=timezone.utc) for t in hourly["time"]
    )
    count = len(times)

    def column(name: str) -> list[Optional[float]]:
        values = hourly.get(name) or [None] * count
        return [None if v is None else float(v) for v in values]

    wind, rain, showers, snow, gusts = (column(name) for name in HOURLY_FIELDS)
    return HourlySeries(
        times=times,
        wind_mph=tuple(wind),
        rain_in_hr=tuple(_sum_optional(r, s) for r, s in zip(rain, showers)),
        snow_in_hr=tuple(snow),
        gust_mph=tuple(gusts),
    )


def _fetch_batch(points: Sequence[LatLon], start: datetime, end: datetime) -> list[HourlySeries]:
    params = {
        "latitude": ",".join(f"{lat:.{COORD_PRECISION}f}" for lat, _ in points),
        "longitude": ",".join(f"{lon:.{COORD_PRECISION}f}" for _, lon in points),
        "hourly": ",".join(HOURLY_FIELDS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "start_hour": floor_hour(start).strftime(_TIME_FORMAT),
        "end_hour": floor_hour(end).strftime(_TIME_FORMAT),
    }
    data = get_json(
        service_url("OPEN_METEO_BASE_URL", "/v1/forecast"),
        params,
        service="weather",
        cache_ttl_seconds=WEATHER_CACHE_TTL_SECONDS,
    )
    bodies = data if isinstance(data, list) else [data]
    if len(bodies) != len(points):
        raise UpstreamUnavailable("The weather service returned data for the wrong number of points.")
    try:
        return [_parse_series(body) for body in bodies]
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamUnavailable("The weather service returned an unexpected response.") from exc


def fetch_hourly_forecasts(
    points: Sequence[LatLon], start: datetime, end: datetime
) -> list[HourlySeries]:
    """Hourly series covering ``[start, end]`` for each point (same order as ``points``).

    Batches of ``MAX_POINTS_PER_REQUEST`` points are fetched concurrently, with at
    most ``WEATHER_MAX_CONCURRENCY`` requests in flight. Any failed batch fails
    the whole call.
    """
    batches = [
        points[offset : offset + MAX_POINTS_PER_REQUEST]
        for offset in range(0, len(points), MAX_POINTS_PER_REQUEST)
    ]
    if not batches:
        return []
    if len(batches) == 1:
        return _fetch_batch(batches[0], start, end)
    workers = min(settings.ROUTING_SERVICES["WEATHER_MAX_CONCURRENCY"], len(batches))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="open-meteo") as pool:
        results = list(pool.map(lambda batch: _fetch_batch(batch, start, end), batches))
    return [series for batch in results for series in batch]
