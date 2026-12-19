"""The rules check runs the brief's rules through the real risk engine."""
from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from routing.services import rules_check

RULES_URL = "/api/rules/check/"


def _cases(report, section_id):
    return next(s for s in report["sections"] if s["id"] == section_id)["cases"]


def test_every_rule_in_the_brief_passes():
    report = rules_check.run()
    failed = [c["name"] for s in report["sections"] for c in s["cases"] if not c["passed"]]
    assert failed == []
    assert report["all_passed"] is True


def test_each_recommendation_criterion_decides_one_case():
    deciding = {c["actual"]["decided_by"] for c in _cases(rules_check.run(), "recommendation")}
    assert {"severe_miles", "high_miles", "average_risk", "travel_time"} <= deciding


def test_severe_miles_beat_fewer_high_miles_and_a_faster_trip():
    case = next(c for c in _cases(rules_check.run(), "recommendation") if c["actual"]["decided_by"] == "severe_miles")
    routes = {r["label"]: r for r in case["input"]["routes"]}
    winner, loser = routes[case["actual"]["recommended"]], routes[case["expected"]["loser"]]
    assert winner["severe_miles"] < loser["severe_miles"]
    assert winner["high_miles"] > loser["high_miles"]
    assert winner["duration_hours"] > loser["duration_hours"]


def test_load_rules_cover_both_overrides_at_their_strict_limits():
    loads = {(c["input"]["wind_mph"], c["input"]["load_lb"]): c["actual"]["level"] for c in _cases(rules_check.run(), "load")}
    assert loads[(50, 30_000)] == "Severe" and loads[(50, 30_001)] == "No Travel"
    assert loads[(40, 40_000)] == "High" and loads[(40, 40_001)] == "Severe"
    assert loads[(55, 1_000)] == "No Travel"


def test_thresholds_cover_every_band_edge_of_each_condition():
    cases = _cases(rules_check.run(), "thresholds")
    for condition in ("wind", "rain", "snow"):
        labels = {c["actual"]["level"] for c in cases if c["input"]["condition"] == condition}
        assert labels == {"Low", "Moderate", "High", "Severe", "No Travel"}


@pytest.mark.parametrize("check, args", [
    (rules_check.threshold_case, ("wind", 50.0, "Low")),
    (rules_check.load_case, (50.0, 35_000, "Severe")),
])
def test_a_wrong_expectation_is_reported_as_failed(check, args):
    assert check(*args)["passed"] is False


def test_endpoint_returns_the_report_without_calling_outside_services(mocked):
    res = APIClient().get(RULES_URL)
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True and body["data"]["all_passed"] is True
    assert [s["id"] for s in body["data"]["sections"]] == ["recommendation", "load", "thresholds"]
    assert len(mocked.calls) == 0
