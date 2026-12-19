"""Shows each rule in the brief deciding a fixed case, using the real risk engine.

Live weather is usually calm, so a normal plan rarely exercises the High,
Severe and No Travel rules or the later recommendation criteria. These cases
run the same functions the planner uses and report the expected result next
to the actual one. Nothing here calls an outside service.
"""
from __future__ import annotations

from typing import Any, Callable

from routing.services.risk_engine import (
    RiskLevel,
    RouteRiskInput,
    apply_load_override,
    classify_rain,
    classify_snow,
    classify_wind,
    explain_recommendation,
    rank_routes,
)

SECONDS_PER_HOUR = 3600
_CLASSIFIERS: dict[str, Callable[[float], RiskLevel]] = {
    "wind": classify_wind, "rain": classify_rain, "snow": classify_snow,
}
_UNITS = {"wind": "mph", "rain": "in/hr", "snow": "in/hr"}

# (condition, value, expected level): both sides of every band edge in the brief's table.
THRESHOLD_CASES = (
    ("wind", 24.9, "Low"), ("wind", 25, "Moderate"), ("wind", 34.9, "Moderate"), ("wind", 35, "High"),
    ("wind", 44.9, "High"), ("wind", 45, "Severe"), ("wind", 54.9, "Severe"), ("wind", 55, "No Travel"),
    ("rain", 0.09, "Low"), ("rain", 0.10, "Moderate"), ("rain", 0.24, "Moderate"), ("rain", 0.25, "High"),
    ("rain", 0.49, "High"), ("rain", 0.50, "Severe"), ("rain", 1.00, "Severe"), ("rain", 1.01, "No Travel"),
    ("snow", 0.4, "Low"), ("snow", 0.5, "Moderate"), ("snow", 0.9, "Moderate"), ("snow", 1.0, "High"),
    ("snow", 1.9, "High"), ("snow", 2.0, "Severe"), ("snow", 3.0, "Severe"), ("snow", 3.1, "No Travel"),
)

# (wind mph, load lb, expected level, rule)
LOAD_CASES = (
    (55, 1_000, "No Travel", "≥55 mph is No Travel for any load"),
    (50, 30_000, "Severe", "45–54 mph at exactly 30,000 lb stays Severe (the rule says > 30,000)"),
    (50, 30_001, "No Travel", "45–54 mph + >30,000 lb → No Travel"),
    (40, 40_000, "High", "35–44 mph at exactly 40,000 lb stays High (the rule says > 40,000)"),
    (40, 40_001, "Severe", "35–44 mph + >40,000 lb → Severe"),
    (30, 80_000, "Moderate", "Below 35 mph the load changes nothing"),
)


def _route(label: str, hours: float, *, severe=0.0, high=0.0, moderate=0.0, low=0.0, no_travel=0.0) -> dict[str, Any]:
    return {
        "label": label, "duration_hours": hours, "no_travel_miles": no_travel, "severe_miles": severe,
        "high_miles": high, "moderate_miles": moderate, "low_miles": low,
    }


# (name, routes, expected recommended label, expected loser label, expected deciding criterion)
RECOMMENDATION_CASES = (
    ("1. Fewest Severe miles wins, even with more High miles and a longer trip",
     (_route("A", 12, high=100, low=500), _route("B", 10, severe=20, low=580)), "A", "B", "severe_miles"),
    ("2. Severe miles tie: fewest High miles wins, even on a longer trip",
     (_route("A", 12, severe=10, high=20, low=570), _route("B", 10, severe=10, high=60, low=530)), "A", "B", "high_miles"),
    ("3. Severe and High tie: lowest average risk wins, even on a longer trip",
     (_route("A", 12, moderate=50, low=550), _route("B", 10, moderate=200, low=400)), "A", "B", "average_risk"),
    ("4. Everything else ties: shortest travel time wins",
     (_route("A", 10, moderate=50, low=550), _route("B", 12, moderate=50, low=550)), "A", "B", "travel_time"),
    ("A route with any No Travel miles is never recommended, even if it is otherwise best",
     (_route("A", 9, no_travel=5, low=595), _route("B", 12, severe=30, low=570)), "B", "A", "only_eligible"),
)


def threshold_case(condition: str, value: float, expected: str) -> dict[str, Any]:
    actual = _CLASSIFIERS[condition](value).label
    return {
        "name": f"{condition.capitalize()} {value} {_UNITS[condition]} → {expected}",
        "input": {"condition": condition, "value": value},
        "expected": {"level": expected}, "actual": {"level": actual}, "passed": actual == expected,
    }


def load_case(wind_mph: float, load_lb: float, expected: str, rule: str = "") -> dict[str, Any]:
    actual = apply_load_override(wind_mph, load_lb).label
    return {
        "name": rule or f"{wind_mph} mph + {load_lb:,} lb → {expected}",
        "input": {"wind_mph": wind_mph, "load_lb": load_lb},
        "expected": {"level": expected}, "actual": {"level": actual}, "passed": actual == expected,
    }


def _risk_input(index: int, route: dict[str, Any]) -> RouteRiskInput:
    miles = {
        RiskLevel.NO_TRAVEL.label: route["no_travel_miles"], RiskLevel.SEVERE.label: route["severe_miles"],
        RiskLevel.HIGH.label: route["high_miles"], RiskLevel.MODERATE.label: route["moderate_miles"],
        RiskLevel.LOW.label: route["low_miles"],
    }
    return RouteRiskInput(route_id=index, duration_seconds=route["duration_hours"] * SECONDS_PER_HOUR, segment_miles=miles)


def recommendation_case(name: str, routes, expected: str, loser: str, criterion: str) -> dict[str, Any]:
    ranked = rank_routes([_risk_input(i, route) for i, route in enumerate(routes)])
    decision = explain_recommendation(ranked)
    labels = {i: route["label"] for i, route in enumerate(routes)}
    recommended = None if decision.recommended is None else labels[decision.recommended.route_id]
    averages = {labels[r.route_id]: r.average_risk for r in ranked}
    return {
        "name": name,
        "input": {"routes": [{**route, "average_risk": averages[route["label"]]} for route in routes]},
        "expected": {"recommended": expected, "loser": loser, "decided_by": criterion},
        "actual": {"recommended": recommended, "decided_by": decision.criterion,
                   "ranking": [labels[r.route_id] for r in ranked]},
        "passed": recommended == expected and decision.criterion == criterion,
    }


def run() -> dict[str, Any]:
    sections = [
        {"id": "recommendation", "title": "Route recommendation order",
         "cases": [recommendation_case(*case) for case in RECOMMENDATION_CASES]},
        {"id": "load", "title": "Load rules", "cases": [load_case(*case) for case in LOAD_CASES]},
        {"id": "thresholds", "title": "Risk thresholds",
         "cases": [threshold_case(*case) for case in THRESHOLD_CASES]},
    ]
    return {"all_passed": all(c["passed"] for s in sections for c in s["cases"]), "sections": sections}
