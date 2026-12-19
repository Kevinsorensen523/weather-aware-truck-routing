"""Unit tests for geometry helpers: Haversine, checkpoint sampling, ETA."""
from datetime import datetime, timedelta, timezone

import pytest

from routing.services.geo_utils import (
    ALLOWED_SAMPLING_INTERVALS_MILES,
    Checkpoint,
    attach_etas,
    cumulative_miles,
    eta_at_mile,
    haversine_miles,
    sample_checkpoints,
)

DEPARTURE = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
# One degree of longitude on the equator is ~69.09 statute miles.
EQUATOR_LINE = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]


class TestHaversine:
    def test_zero_distance(self):
        assert haversine_miles(40.0, -100.0, 40.0, -100.0) == 0.0

    def test_known_city_pair(self):
        # New York City -> Los Angeles is ~2,445 miles great-circle.
        assert haversine_miles(40.7128, -74.0060, 34.0522, -118.2437) == pytest.approx(2445, abs=5)

    def test_symmetric(self):
        a = haversine_miles(41.88, -87.63, 39.74, -104.99)
        b = haversine_miles(39.74, -104.99, 41.88, -87.63)
        assert a == pytest.approx(b)


class TestCumulativeMiles:
    def test_monotonic_and_starts_at_zero(self):
        miles = cumulative_miles(EQUATOR_LINE)
        assert miles[0] == 0.0
        assert miles[1] == pytest.approx(69.09, abs=0.1)
        assert miles[2] == pytest.approx(138.18, abs=0.2)

    def test_empty(self):
        assert cumulative_miles([]) == []


class TestSampleCheckpoints:
    def test_allowed_intervals(self):
        assert ALLOWED_SAMPLING_INTERVALS_MILES == (10, 25, 50)

    @pytest.mark.parametrize("interval", [10, 25, 50])
    def test_spacing_includes_origin_and_destination(self, interval):
        checkpoints = sample_checkpoints(EQUATOR_LINE, interval)
        miles = [c.mile for c in checkpoints]
        assert miles[0] == 0.0
        assert miles[-1] == pytest.approx(138.18, abs=0.2)
        interior = miles[1:-1]
        assert interior == pytest.approx([interval * (i + 1) for i in range(len(interior))])
        assert all(isinstance(c, Checkpoint) for c in checkpoints)

    def test_interpolated_position(self):
        checkpoints = sample_checkpoints(EQUATOR_LINE, 50)
        second = checkpoints[1]
        assert second.lat == pytest.approx(0.0, abs=1e-9)
        assert second.lon == pytest.approx(50 / 69.09, abs=1e-3)

    def test_count_for_25_miles(self):
        # 138.18 mi -> 0, 25, 50, 75, 100, 125, end
        assert len(sample_checkpoints(EQUATOR_LINE, 25)) == 7

    def test_destination_not_duplicated_on_exact_multiple(self):
        line = [(0.0, 0.0), (0.0, 1.0)]
        total = cumulative_miles(line)[-1]
        checkpoints = sample_checkpoints(line, 10)
        assert checkpoints[-1].mile == pytest.approx(total)
        assert checkpoints[-2].mile < total - 1e-6

    def test_rejects_unsupported_interval(self):
        with pytest.raises(ValueError):
            sample_checkpoints(EQUATOR_LINE, 15)

    def test_rejects_short_geometry(self):
        with pytest.raises(ValueError):
            sample_checkpoints([(0.0, 0.0)], 10)

    def test_skips_duplicate_vertices(self):
        line = [(0.0, 0.0), (0.0, 0.0), (0.0, 1.0)]
        assert len(sample_checkpoints(line, 50)) == 3


class TestEta:
    def test_proportional_eta(self):
        eta = eta_at_mile(DEPARTURE, mile=50, total_miles=100, total_duration_seconds=7200)
        assert eta == DEPARTURE + timedelta(hours=1)

    def test_zero_length_route(self):
        assert eta_at_mile(DEPARTURE, 0, 0, 0) == DEPARTURE

    def test_requires_timezone(self):
        with pytest.raises(ValueError):
            eta_at_mile(datetime(2026, 1, 1), 1, 2, 3)

    def test_attach_etas(self):
        checkpoints = sample_checkpoints(EQUATOR_LINE, 50)
        timed = attach_etas(checkpoints, DEPARTURE, total_duration_seconds=3600 * 2)
        assert timed[0].eta == DEPARTURE
        assert timed[-1].eta == DEPARTURE + timedelta(hours=2)
        assert timed[1].eta < timed[2].eta
        assert timed[1].lat == checkpoints[1].lat
