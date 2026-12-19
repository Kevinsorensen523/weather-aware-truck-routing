"""C2: parallel Open-Meteo batches and the per-route checkpoint cap."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from rest_framework.test import APIClient

from routing.exceptions import UpstreamUnavailable
from routing.services import weather
from tests.conftest import (
    OPEN_METEO_URL,
    future_departure,
    open_meteo_callback,
    register_happy_path,
)

T0 = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
PLAN_URL = "/api/routes/plan/"


def _points(n):
    return [(30.0 + i * 0.01, -100.0) for i in range(n)]


class TestParallelWeather:
    def test_results_keep_input_order_across_batches(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback(
            wind_fn=lambda lat, lon: round((lat - 30.0) * 100)))
        points = _points(weather.MAX_POINTS_PER_REQUEST * 3 + 7)
        series = weather.fetch_hourly_forecasts(points, T0, T0 + timedelta(hours=1))
        assert [s.wind_mph[0] for s in series] == [float(i) for i in range(len(points))]
        assert len(mocked.calls) == 4

    def test_concurrency_is_bounded(self, mocked, settings):
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "WEATHER_MAX_CONCURRENCY": 2}
        lock, active, peak = threading.Lock(), [0], [0]
        inner = open_meteo_callback()

        def slow(request):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            return inner(request)

        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=slow)
        weather.fetch_hourly_forecasts(_points(weather.MAX_POINTS_PER_REQUEST * 6), T0, T0)
        assert peak[0] == 2

    def test_batches_run_in_parallel(self, mocked):
        inner = open_meteo_callback()

        def slow(request):
            time.sleep(0.1)
            return inner(request)

        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=slow)
        started = time.monotonic()
        weather.fetch_hourly_forecasts(_points(weather.MAX_POINTS_PER_REQUEST * 4), T0, T0)
        assert time.monotonic() - started < 0.3  # sequential would take ~0.4 s

    def test_one_failed_batch_fails_the_request(self, mocked):
        calls = []
        inner = open_meteo_callback()

        def flaky(request):
            calls.append(1)
            if len(calls) == 2:
                return 500, {}, json.dumps({"error": True})
            return inner(request)

        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=flaky)
        with pytest.raises(UpstreamUnavailable):
            weather.fetch_hourly_forecasts(_points(weather.MAX_POINTS_PER_REQUEST * 3), T0, T0)


class TestPlannerBatchesAllRoutesTogether:
    def test_one_weather_window_for_every_route(self, mocked):
        register_happy_path(mocked)
        body = {"origin": "Chicago, IL", "destination": "St. Louis, MO",
                "departure_datetime": future_departure().isoformat(),
                "load_weight_lb": 20000, "sampling_interval_miles": 25}
        res = APIClient().post(PLAN_URL, body, format="json")
        assert res.status_code == 200
        weather_calls = [c for c in mocked.calls if c.request.url.startswith(OPEN_METEO_URL)]
        # 2 routes x ~13 checkpoints fit in one batch of 50 points
        assert len(weather_calls) == 1
        query = parse_qs(urlparse(weather_calls[0].request.url).query)
        total_checkpoints = sum(len(r["checkpoints"]) for r in res.json()["data"]["routes"])
        assert len(query["latitude"][0].split(",")) == total_checkpoints
        assert all(len(r["heatmap"]["hours"]) == 49 for r in res.json()["data"]["routes"])


class TestCheckpointCap:
    def _plan(self, interval):
        body = {"origin": "Chicago, IL", "destination": "St. Louis, MO",
                "departure_datetime": future_departure().isoformat(),
                "load_weight_lb": 20000, "sampling_interval_miles": interval}
        return APIClient().post(PLAN_URL, body, format="json")

    def test_over_cap_returns_422_with_field_detail(self, mocked, settings):
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "MAX_CHECKPOINTS_PER_ROUTE": 10}
        register_happy_path(mocked)
        res = self._plan(10)
        assert res.status_code == 422
        error = res.json()["error"]
        assert error["code"] == "too_many_checkpoints"
        assert "limit is 10" in error["message"]
        assert "Choose 50 mi" in error["message"]
        assert error["details"]["sampling_interval_miles"] == [error["message"]]
        assert error["details"]["max_checkpoints"] == 10
        assert error["details"]["required_checkpoints"] > 10
        assert not [c for c in mocked.calls if c.request.url.startswith(OPEN_METEO_URL)]

    def test_interval_is_never_changed_silently(self, mocked, settings):
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "MAX_CHECKPOINTS_PER_ROUTE": 10}
        register_happy_path(mocked)
        res = self._plan(50)
        assert res.status_code == 200
        assert res.json()["data"]["request"]["sampling_interval_miles"] == 50

    def test_no_interval_fits(self, mocked, settings):
        settings.ROUTING_SERVICES = {**settings.ROUTING_SERVICES, "MAX_CHECKPOINTS_PER_ROUTE": 2}
        register_happy_path(mocked)
        res = self._plan(50)
        assert res.status_code == 422
        assert "too long" in res.json()["error"]["message"]
