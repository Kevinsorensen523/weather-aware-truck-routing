"""Record the real 2026-03-12 Wyoming wind storm for tests/test_storm_replay.py.

Run manually, with internet access, from backend/:

    DJANGO_DEBUG=true python tests/fixtures/record_storm_replay.py

The script runs the real planner once. Weather comes from the Open-Meteo
Historical Forecast API, which serves archived forecasts with the same
parameters as the live API. Every upstream response (OSRM and Open-Meteo) is
saved together with the exact query parameters that produced it. The replay
test serves those responses back, matched by the same parameters. Re-record
whenever the sampling or timing model changes the requests the planner sends.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.test import override_settings  # noqa: E402

from routing.services import http  # noqa: E402
from routing.services.planner import PlanRequest, plan_routes  # noqa: E402

# Coordinates skip geocoding, so the fixture does not depend on Nominatim.
ORIGIN = "41.1400,-104.8202"       # Cheyenne, WY
DESTINATION = "41.5875,-109.2029"  # Rock Springs, WY
DEPARTURE = datetime(2026, 3, 12, 15, 0, tzinfo=timezone.utc)
LOAD_LB = 20_000
INTERVAL_MILES = 25
HISTORICAL_BASE_URL = "https://historical-forecast-api.open-meteo.com"
FIXTURE = Path(__file__).with_name("storm_2026_03_12.json")


def record() -> dict:
    calls: list[dict] = []
    real_get = http.requests.get

    def recording_get(url, params=None, **kwargs):
        response = real_get(url, params=params, **kwargs)
        service = "osrm" if "osrm" in url else "weather" if "open-meteo" in url else "other"
        calls.append({"service": service, "params": dict(params or {}), "body": response.json()})
        return response

    services = {**settings.ROUTING_SERVICES, "OPEN_METEO_BASE_URL": HISTORICAL_BASE_URL,
                "ALERTS_ENABLED": False}
    request = PlanRequest(ORIGIN, DESTINATION, DEPARTURE, LOAD_LB, INTERVAL_MILES)
    with override_settings(ROUTING_SERVICES=services), \
            mock.patch.object(http.requests, "get", recording_get):
        plan = plan_routes(request)

    unexpected = [c for c in calls if c["service"] == "other"]
    if unexpected:
        raise RuntimeError(f"Unexpected upstream calls: {unexpected}")
    return {
        "meta": {
            "event": "Wyoming I-80 wind storm",
            "origin": ORIGIN, "destination": DESTINATION,
            "departure": DEPARTURE.isoformat(), "load_weight_lb": LOAD_LB,
            "sampling_interval_miles": INTERVAL_MILES,
            "weather_source": HISTORICAL_BASE_URL,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "advice_at_recording": plan["departure_advice"],
        },
        "calls": [{"service": c["service"], "params": c["params"], "body": c["body"]} for c in calls],
    }


if __name__ == "__main__":
    fixture = record()
    FIXTURE.write_text(json.dumps(fixture, indent=1) + "\n")
    print(f"Saved {len(fixture['calls'])} responses to {FIXTURE}")
    print(fixture["meta"]["advice_at_recording"])
