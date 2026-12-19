"""Unit tests for the pure risk engine (exact Spotter AI rules)."""
import math

import pytest

from routing.services.risk_engine import (
    RiskLevel,
    RouteRiskInput,
    aggregate_segment_miles,
    average_risk,
    explain_recommendation,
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
            # Strict cutoffs: exactly at the limit is not "greater than"
            (54.9, 30_000, S), (54.9, 30_000.5, N), (44.9, 40_000, H), (44.9, 40_000.5, S),
            (45, 40_001, N), (44.9, 80_000, S),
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

    def test_fewer_high_miles_beats_lower_average(self):
        # Route 0: 10 High mi but avg ~0.02; route 1: 5 High mi but avg 1.5.
        ranked = rank_routes([_route(0, 100, high=10, low=1000), _route(1, 100, high=5, moderate=5)])
        assert ranked[0].route_id == 1

    def test_average_risk_wins_when_moderate_miles_disagree(self):
        # Route 0 has fewer Moderate miles (10) but avg 1.0; route 1 has 50 Moderate mi, avg 0.1.
        ranked = rank_routes([_route(0, 100, moderate=10), _route(1, 100, moderate=50, low=450)])
        assert [r.route_id for r in ranked] == [1, 0]
        assert ranked[0].average_risk == pytest.approx(0.1)
        assert ranked[1].average_risk == pytest.approx(1.0)

    def test_average_risk_beats_shorter_duration(self):
        ranked = rank_routes([_route(0, 100, moderate=10), _route(1, 900, low=10)])
        assert ranked[0].route_id == 1

    def test_equal_risk_falls_back_to_duration(self):
        ranked = rank_routes([_route(0, 300, low=100), _route(1, 200, low=120)])
        assert [r.route_id for r in ranked] == [1, 0]
        assert [r.rank for r in ranked] == [1, 2]

    def test_all_no_travel_means_no_recommendation(self):
        ranked = rank_routes([_route(0, 100, no_travel=1), _route(1, 100, no_travel=2)])
        assert not any(r.is_recommended for r in ranked)
        assert ranked[0].route_id == 0

    def test_duration_breaks_full_tie(self):
        ranked = rank_routes([_route(0, 500, moderate=10, low=10), _route(1, 400, moderate=20, low=20)])
        assert [r.route_id for r in ranked] == [1, 0]

    def test_unknown_miles_are_not_a_tie_breaker(self):
        # Route 0 is mostly unknown but its known miles are all Low (avg 0.0).
        ranked = rank_routes([_route(0, 100, unknown=500, low=10), _route(1, 100, low=100, moderate=1)])
        assert ranked[0].route_id == 0
        assert ranked[0].is_recommended

    def test_entirely_unknown_route_is_never_recommended(self):
        ranked = rank_routes([_route(0, 10, unknown=100), _route(1, 999, severe=50)])
        assert [r.route_id for r in ranked] == [1, 0]
        assert ranked[0].is_recommended
        assert ranked[1].average_risk is None and not ranked[1].is_recommended
        assert ranked[1].is_travelable  # no known No Travel miles

    def test_only_unknown_routes_means_no_recommendation(self):
        ranked = rank_routes([_route(0, 10, unknown=100)])
        assert not ranked[0].is_recommended

    def test_no_travel_is_ineligible_even_with_best_other_stats(self):
        ranked = rank_routes([_route(0, 1, low=500, no_travel=0.5), _route(1, 999, severe=40, high=40)])
        assert [r.route_id for r in ranked] == [1, 0]

    def test_max_risk_level(self):
        ranked = rank_routes([_route(0, 100, low=10, high=2)])
        assert ranked[0].max_risk_level is H

    def test_empty(self):
        assert rank_routes([]) == ()


class TestAverageRisk:
    def test_distance_weighted(self):
        assert average_risk({"Low": 30, "High": 10}) == pytest.approx(0.5)
        assert average_risk({"Severe": 1, "No Travel": 1}) == pytest.approx(3.5)

    def test_unknown_excluded_from_denominator(self):
        assert average_risk({"Moderate": 10, "Unknown": 90}) == pytest.approx(1.0)

    def test_null_when_no_known_miles(self):
        assert average_risk({"Unknown": 10}) is None
        assert average_risk({}) is None


class TestExplainRecommendation:
    @pytest.mark.parametrize(
        "routes, criterion",
        [
            ([_route(0, 100, severe=1), _route(1, 100, high=9)], "severe_miles"),
            ([_route(0, 100, high=2), _route(1, 100, high=1, moderate=9)], "high_miles"),
            ([_route(0, 100, moderate=10), _route(1, 100, moderate=50, low=450)], "average_risk"),
            ([_route(0, 300, low=10), _route(1, 200, low=10)], "travel_time"),
            ([_route(0, 100, low=10), _route(1, 100, low=20)], "tie"),
            ([_route(0, 100, low=10), _route(1, 1, no_travel=1)], "only_eligible"),
        ],
    )
    def test_deciding_criterion(self, routes, criterion):
        decision = explain_recommendation(rank_routes(routes))
        assert decision.criterion == criterion

    def test_runner_up_and_exclusions(self):
        ranked = rank_routes([_route(0, 300, low=10), _route(1, 200, low=10), _route(2, 1, no_travel=3),
                              _route(3, 1, unknown=5)])
        decision = explain_recommendation(ranked)
        assert decision.recommended.route_id == 1 and decision.runner_up.route_id == 0
        assert [r.route_id for r in decision.excluded_no_travel] == [2]
        assert [r.route_id for r in decision.excluded_unknown] == [3]

    def test_no_recommendation(self):
        decision = explain_recommendation(rank_routes([_route(0, 1, no_travel=1)]))
        assert decision.recommended is None and decision.criterion is None
