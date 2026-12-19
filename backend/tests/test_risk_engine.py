"""Unit tests for the pure risk engine (exact Spotter AI rules)."""
import math

import pytest

from routing.services.risk_engine import (
    RiskLevel,
    RouteRiskInput,
    aggregate_segment_miles,
    apply_load_override,
    classify_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    rank_routes,
)

L, M, H, S, N = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


class TestRiskLevel:
    def test_ordering_lowest_to_highest(self):
        assert [int(level) for level in (L, M, H, S, N)] == [0, 1, 2, 3, 4]

    def test_labels(self):
        assert [lvl.label for lvl in RiskLevel] == ["Low", "Moderate", "High", "Severe", "No Travel"]


class TestClassifyWind:
    @pytest.mark.parametrize(
        "mph, expected",
        [
            (0, L), (24.9, L),
            (25, M), (34, M), (34.9, M),
            (35, H), (44, H), (44.9, H),
            (45, S), (54, S), (54.9, S),
            (55, N), (80, N),
        ],
    )
    def test_thresholds(self, mph, expected):
        assert classify_wind(mph) is expected


class TestClassifyRain:
    @pytest.mark.parametrize(
        "in_hr, expected",
        [
            (0, L), (0.099, L),
            (0.10, M), (0.249, M),
            (0.25, H), (0.499, H),
            (0.50, S), (1.00, S),
            (1.001, N), (2.5, N),
        ],
    )
    def test_thresholds(self, in_hr, expected):
        assert classify_rain(in_hr) is expected


class TestClassifySnow:
    @pytest.mark.parametrize(
        "in_hr, expected",
        [
            (0, L), (0.49, L),
            (0.5, M), (0.99, M),
            (1.0, H), (1.99, H),
            (2.0, S), (3.0, S),
            (3.01, N), (6, N),
        ],
    )
    def test_thresholds(self, in_hr, expected):
        assert classify_snow(in_hr) is expected


class TestInvalidInputs:
    @pytest.mark.parametrize("fn", [classify_wind, classify_rain, classify_snow])
    @pytest.mark.parametrize("value", [-0.1, math.nan, math.inf])
    def test_rejects_invalid_values(self, fn, value):
        with pytest.raises(ValueError):
            fn(value)

    def test_rejects_negative_load(self):
        with pytest.raises(ValueError):
            apply_load_override(30, -1)


class TestLoadOverride:
    @pytest.mark.parametrize(
        "wind, load, expected",
        [
            # >= 55 mph -> No Travel for any load
            (55, 0, N), (70, 10_000, N), (55, 80_000, N),
            # 45-54 mph and load > 30,000 -> No Travel
            (45, 30_001, N), (54.9, 45_000, N),
            (45, 30_000, S), (50, 10_000, S),
            # 35-44 mph and load > 40,000 -> Severe
            (35, 40_001, S), (44.9, 60_000, S),
            (35, 40_000, H), (40, 20_000, H),
            # Below 35 mph the load never changes the wind level
            (34.9, 80_000, M), (10, 80_000, L),
        ],
    )
    def test_rules(self, wind, load, expected):
        assert apply_load_override(wind, load) is expected


class TestClassifyCheckpoint:
    def test_overall_is_highest_condition(self):
        result = classify_checkpoint(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0.6, load_weight_lb=20_000)
        assert result.wind is L and result.rain is H and result.snow is M
        assert result.overall is H
        assert result.drivers == ("rain",)

    def test_load_override_drives_overall(self):
        result = classify_checkpoint(wind_mph=46, rain_in_hr=0, snow_in_hr=0, load_weight_lb=35_000)
        assert result.wind is N
        assert result.overall is N
        assert result.drivers == ("wind",)

    def test_ties_list_every_driver(self):
        result = classify_checkpoint(wind_mph=26, rain_in_hr=0.1, snow_in_hr=0.0, load_weight_lb=0)
        assert result.overall is M
        assert result.drivers == ("wind", "rain")

    def test_all_low_has_no_drivers(self):
        result = classify_checkpoint(wind_mph=5, rain_in_hr=0, snow_in_hr=0, load_weight_lb=0)
        assert result.overall is L
        assert result.drivers == ()

    def test_missing_values_are_ignored(self):
        result = classify_checkpoint(wind_mph=None, rain_in_hr=0.6, snow_in_hr=None, load_weight_lb=0)
        assert result.wind is None and result.snow is None
        assert result.overall is S

    def test_all_missing_is_unknown(self):
        result = classify_checkpoint(wind_mph=None, rain_in_hr=None, snow_in_hr=None, load_weight_lb=0)
        assert result.overall is None
        assert result.drivers == ()


class TestAggregateSegmentMiles:
    def test_segment_takes_worse_endpoint(self):
        miles = aggregate_segment_miles([(0, L), (10, L), (20, H), (30, L)])
        assert miles == {"Low": 10.0, "Moderate": 0.0, "High": 20.0, "Severe": 0.0, "No Travel": 0.0, "Unknown": 0.0}

    def test_uneven_final_segment(self):
        miles = aggregate_segment_miles([(0, M), (25, M), (31.4, S)])
        assert miles["Moderate"] == 25.0
        assert miles["Severe"] == pytest.approx(6.4)

    def test_unknown_endpoint_uses_known_one(self):
        miles = aggregate_segment_miles([(0, None), (10, M), (20, None), (30, None)])
        assert miles["Moderate"] == 20.0
        assert miles["Unknown"] == 10.0

    def test_unsorted_input_is_sorted(self):
        assert aggregate_segment_miles([(10, S), (0, L)])["Severe"] == 10.0

    def test_single_point_has_zero_miles(self):
        assert sum(aggregate_segment_miles([(0, H)]).values()) == 0.0

    def test_does_not_mutate_input(self):
        points = [(10, S), (0, L)]
        aggregate_segment_miles(points)
        assert points == [(10, S), (0, L)]


def _route(route_id, duration, **miles):
    base = {lvl.label: 0.0 for lvl in RiskLevel} | {"Unknown": 0.0}
    mapping = {"low": "Low", "moderate": "Moderate", "high": "High", "severe": "Severe", "no_travel": "No Travel", "unknown": "Unknown"}
    for key, value in miles.items():
        base[mapping[key]] = value
    return RouteRiskInput(route_id=route_id, duration_seconds=duration, segment_miles=base)


class TestRankRoutes:
    def test_no_travel_routes_rank_last(self):
        ranked = rank_routes([_route(0, 100, low=90, no_travel=1), _route(1, 500, severe=200)])
        assert [r.route_id for r in ranked] == [1, 0]
        assert ranked[0].is_recommended and ranked[0].is_travelable
        assert not ranked[1].is_travelable and not ranked[1].is_recommended

    def test_fewer_severe_miles_wins_over_high(self):
        ranked = rank_routes([_route(0, 100, severe=5), _route(1, 200, high=300)])
        assert ranked[0].route_id == 1

    def test_fewer_high_then_moderate_miles(self):
        ranked = rank_routes([_route(0, 100, high=10), _route(1, 100, high=5, moderate=500)])
        assert ranked[0].route_id == 1
        ranked = rank_routes([_route(0, 100, moderate=10), _route(1, 100, moderate=5)])
        assert ranked[0].route_id == 1

    def test_equal_risk_falls_back_to_duration(self):
        ranked = rank_routes([_route(0, 300, low=100), _route(1, 200, low=120)])
        assert [r.route_id for r in ranked] == [1, 0]
        assert [r.rank for r in ranked] == [1, 2]

    def test_all_no_travel_means_no_recommendation(self):
        ranked = rank_routes([_route(0, 100, no_travel=1), _route(1, 100, no_travel=2)])
        assert not any(r.is_recommended for r in ranked)
        assert ranked[0].route_id == 0

    def test_unknown_miles_rank_above_high(self):
        ranked = rank_routes([_route(0, 100, unknown=5), _route(1, 100, high=50)])
        assert ranked[0].route_id == 1
        ranked = rank_routes([_route(0, 100, unknown=5), _route(1, 100, severe=1)])
        assert ranked[0].route_id == 0

    def test_max_risk_level(self):
        ranked = rank_routes([_route(0, 100, low=10, high=2)])
        assert ranked[0].max_risk_level is H

    def test_empty(self):
        assert rank_routes([]) == ()
