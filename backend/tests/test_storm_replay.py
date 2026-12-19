"""Replay of a real storm: the 2026-03-12 wind event on I-80 in Wyoming.

Live plans almost always read Low because sustained winds rarely reach the
High and Severe bands. This test feeds the planner the real route and the
archived forecast for that day (recorded by fixtures/record_storm_replay.py),
so the High, Severe and No Travel rules run against real data, not synthetic
wind. Every upstream request must match a recorded one exactly; a miss fails
the test and means the fixture needs re-recording.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.test import override_settings
from django.conf import settings

from routing.services import osrm, planner
from routing.services.planner import PlanRequest, plan_routes

FIXTURE = Path(__file__).parent / "fixtures" / "storm_2026_03_12.json"
HISTORICAL_BASE_URL = "https://historical-forecast-api.open-meteo.com"
OSRM_PATTERN = re.compile(r"https://router\.project-osrm\.org/route/v1/driving/.*")


def _params_key(params: dict) -> str:
    return json.dumps({k: str(v) for k, v in params.items()}, sort_keys=True)


@pytest.fixture(scope="module")
def storm():
    return json.loads(FIXTURE.read_text())


@pytest.fixture
def replay(mocked, storm, monkeypatch):
    """Serve recorded responses; collect any request that was not recorded.

    The storm corridor has one road (I-80), so the live three-route search would
    reject it. The replay feeds the recorded OSRM route straight to the planner to
    keep testing the risk rules on real weather.
    """
    monkeypatch.setattr(planner.route_search, "find_three_routes", lambda o, d, **_: osrm.fetch_routes(o, d))
    recorded = {(c["service"], _params_key(c["params"])): c["body"] for c in storm["calls"]}
    misses: list[str] = []

    def serve(service):
        def _callback(request):
            query = {k: v[0] for k, v in parse_qs(urlparse(request.url).query).items()}
            body = recorded.get((service, _params_key(query)))
            if body is None:
                misses.append(f"{service}: {query}")
                return 500, {}, "not recorded"
            return 200, {"Content-Type": "application/json"}, json.dumps(body)
        return _callback

    mocked.add_callback(responses.GET, OSRM_PATTERN, callback=serve("osrm"))
    mocked.add_callback(responses.GET, f"{HISTORICAL_BASE_URL}/v1/forecast", callback=serve("weather"))
    services = {**settings.ROUTING_SERVICES, "OPEN_METEO_BASE_URL": HISTORICAL_BASE_URL,
                "ALERTS_ENABLED": False}
    with override_settings(ROUTING_SERVICES=services):
        yield misses


def _plan(storm, misses, load_lb=None):
    meta = storm["meta"]
    request = PlanRequest(
        origin=meta["origin"], destination=meta["destination"],
        departure_datetime=datetime.fromisoformat(meta["departure"]),
        load_weight_lb=meta["load_weight_lb"] if load_lb is None else load_lb,
        sampling_interval_miles=meta["sampling_interval_miles"],
    )
    plan = plan_routes(request)
    assert not misses, "Request not in the fixture; re-record it:\n" + "\n".join(misses)
    return plan


def _miles(route, level):
    return route["segment_miles"].get(level, 0.0)


def _levels(route):
    return [cp["risk"]["overall"]["label"] for cp in route["checkpoints"]]


def test_real_storm_data_covers_every_checkpoint(replay, storm):
    route = _plan(storm, replay)["routes"][0]
    assert route["checkpoints"], "the replay produced no checkpoints"
    assert "Unknown" not in _levels(route)
    assert route["roads"], "OSRM steps were recorded, so road names must be present"


def test_storm_puts_severe_miles_on_i80(replay, storm):
    plan = _plan(storm, replay)
    route = plan["routes"][0]
    assert _miles(route, "Severe") > 0
    # Arlington and Elk Mountain, about 75-100 miles west of Cheyenne on I-80.
    arlington = [cp for cp in route["checkpoints"] if 75 <= cp["mile"] <= 100]
    assert arlington and all(cp["risk"]["overall"]["label"] == "Severe" for cp in arlington)
    assert all(cp["road"] == "I-80" for cp in arlington)
    # Every Severe checkpoint comes from sustained wind in the 45-54 mph band.
    for cp in route["checkpoints"]:
        if cp["risk"]["overall"]["label"] == "Severe":
            assert cp["risk"]["drivers"] == ["wind"]
            assert 45 <= cp["weather"]["wind_mph"] < 55


def test_heavy_load_turns_the_same_wind_into_no_travel(replay, storm):
    light = _plan(storm, replay)["routes"][0]
    heavy_plan = _plan(storm, replay, load_lb=35_000)
    heavy = heavy_plan["routes"][0]
    for before, after in zip(light["checkpoints"], heavy["checkpoints"]):
        if before["risk"]["overall"]["label"] == "Severe":
            assert after["risk"]["overall"]["label"] == "No Travel"
    assert _miles(heavy, "No Travel") > 0
    assert heavy["is_travelable"] is False
    assert heavy_plan["recommended_route_id"] is None


def test_departure_advice_waits_for_the_storm_to_pass(replay, storm):
    plan = _plan(storm, replay)
    now, *later = plan["departure_options"]
    assert now["offset_hours"] == 0 and now["severe_miles"] > 0
    by_offset = {o["offset_hours"]: o for o in later}
    # Three hours later the truck meets the peak: sustained wind of 55 mph or more.
    assert by_offset[3]["no_travel_miles"] > 0
    calm = [o for o in later if o["severe_miles"] == 0 and o["no_travel_miles"] == 0]
    assert calm, "some later departure should avoid the Severe miles"
    best = next(o for o in plan["departure_options"] if o["is_best"])
    assert best["offset_hours"] == calm[0]["offset_hours"]
    assert plan["departure_advice"].startswith(f"Leaving {best['offset_hours']} h later is safer")
