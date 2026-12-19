"""Unit tests for the HTTP-backed services (geocoding, OSRM, Open-Meteo, planner helpers)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
import requests
import responses

from routing.exceptions import (
    LocationNotFound,
    NoRouteFound,
    UpstreamTimeout,
    UpstreamUnavailable,
)
from routing.services import geocoding, osrm, weather
from routing.services.geocoding import Location, parse_lat_lon
from routing.services.planner import downsample
from tests.conftest import (
    NOMINATIM_URL,
    OPEN_METEO_URL,
    OSRM_URL_PREFIX,
    GUST_OFFSET_MPH,
    open_meteo_callback,
    osrm_payload,
)

T0 = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
OSRM_RE = re.compile(OSRM_URL_PREFIX.replace(".", r"\.") + ".*")


class TestParseLatLon:
    @pytest.mark.parametrize("text", ["41.8,-87.6", " 41.8 , -87.6 ", "41.8, -87.6"])
    def test_valid(self, text):
        assert parse_lat_lon(text) == (41.8, -87.6)

    @pytest.mark.parametrize("text", ["Chicago", "91,0", "0,181", "1,2,3", ""])
    def test_invalid(self, text):
        assert parse_lat_lon(text) is None


class TestGeocoding:
    def test_lookup_and_cache(self, mocked):
        mocked.add(responses.GET, NOMINATIM_URL, json=[{"lat": "1.5", "lon": "2.5", "display_name": "X"}])
        first = geocoding.geocode("Somewhere")
        second = geocoding.geocode("  somewhere ")
        assert first == second == Location(name="X", lat=1.5, lon=2.5)
        assert len(mocked.calls) == 1
        sent = mocked.calls[0].request
        assert "countrycodes=us" in sent.url
        assert sent.headers["User-Agent"].startswith("weather-aware-truck-routing")

    def test_not_found_is_not_cached(self, mocked):
        mocked.add(responses.GET, NOMINATIM_URL, json=[])
        for _ in range(2):
            with pytest.raises(LocationNotFound):
                geocoding.geocode("Atlantis")
        assert len(mocked.calls) == 2

    def test_malformed_payload(self, mocked):
        mocked.add(responses.GET, NOMINATIM_URL, json=[{"lat": "abc"}])
        with pytest.raises(UpstreamUnavailable):
            geocoding.geocode("Broken")

    def test_coordinates_bypass(self, mocked):
        assert geocoding.geocode("10,20") == Location(name="10.0000, 20.0000", lat=10.0, lon=20.0)
        assert len(mocked.calls) == 0


class TestOsrm:
    def test_parses_routes_and_converts_units(self, mocked):
        mocked.add(responses.GET, OSRM_RE, json=osrm_payload())
        routes = osrm.fetch_routes(Location("a", 41.8781, -87.6298), Location("b", 38.627, -90.1994))
        assert len(routes) == 3
        assert routes[0].route_id == 0
        assert routes[0].distance_miles == pytest.approx(298.26, abs=0.01)
        assert routes[0].coordinates[0] == (41.8781, -87.6298)
        assert routes[1].summary == "I 74, I 55"
        url = mocked.calls[0].request.url
        assert "-87.629800,41.878100;-90.199400,38.627000" in url
        assert "alternatives=3" in url and "geometries=geojson" in url

    def test_caps_at_three_routes(self, mocked):
        many = [{"coords": [[0, 0], [1, 1]], "distance": 1000, "duration": 60, "summary": ""}] * 5
        mocked.add(responses.GET, OSRM_RE, json=osrm_payload(many))
        assert len(osrm.fetch_routes(Location("a", 0, 0), Location("b", 1, 1))) == 3

    def test_no_route(self, mocked):
        mocked.add(responses.GET, OSRM_RE, json={"code": "NoRoute"})
        with pytest.raises(NoRouteFound):
            osrm.fetch_routes(Location("a", 0, 0), Location("b", 1, 1))

    def test_http_400_with_osrm_code_is_no_route(self, mocked):
        mocked.add(responses.GET, OSRM_RE, status=400, json={"code": "NoSegment"})
        with pytest.raises(NoRouteFound):
            osrm.fetch_routes(Location("a", 0, 0), Location("b", 1, 1))

    def test_connection_error(self, mocked):
        mocked.add(responses.GET, OSRM_RE, body=requests.exceptions.ConnectionError("down"))
        with pytest.raises(UpstreamUnavailable):
            osrm.fetch_routes(Location("a", 0, 0), Location("b", 1, 1))

    def test_timeout(self, mocked):
        mocked.add(responses.GET, OSRM_RE, body=requests.exceptions.ConnectTimeout("slow"))
        with pytest.raises(UpstreamTimeout):
            osrm.fetch_routes(Location("a", 0, 0), Location("b", 1, 1))


class TestWeather:
    def test_single_point_dict_response(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback(rain=0.2))
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0 + timedelta(hours=3))
        assert len(series.times) == 4
        sample = series.at(T0 + timedelta(hours=1, minutes=20))
        assert sample.forecast_time == T0 + timedelta(hours=1)
        assert sample.wind_mph == 8.0 and sample.rain_in_hr == 0.2 and sample.snow_in_hr == 0.0
        query = mocked.calls[0].request.url
        assert "wind_speed_unit=mph" in query and "precipitation_unit=inch" in query

    def test_rounds_to_nearest_hour(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback())
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0 + timedelta(hours=3))
        assert series.at(T0 + timedelta(minutes=31)).forecast_time == T0 + timedelta(hours=1)

    def test_out_of_range_is_none(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback())
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0 + timedelta(hours=1))
        assert series.at(T0 + timedelta(hours=5)) is None

    def test_batches_many_points(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback())
        points = [(40.0 + i * 0.01, -90.0) for i in range(weather.MAX_POINTS_PER_REQUEST + 5)]
        result = weather.fetch_hourly_forecasts(points, T0, T0 + timedelta(hours=1))
        assert len(result) == len(points)
        assert len(mocked.calls) == 2

    def test_null_values_become_none(self, mocked):
        body = {"hourly": {"time": ["2026-12-20T08:00"], "wind_speed_10m": [None],
                           "rain": [0.1], "showers": [None], "snowfall": [None]}}
        mocked.add(responses.GET, OPEN_METEO_URL, json=body)
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0)
        sample = series.at(T0)
        assert sample.wind_mph is None and sample.snow_in_hr is None
        assert sample.rain_in_hr == pytest.approx(0.1)

    def test_gusts_are_parsed_and_requested(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback())
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0 + timedelta(hours=1))
        assert series.at(T0).gust_mph == pytest.approx(8.0 + GUST_OFFSET_MPH)
        assert "wind_gusts_10m" in mocked.calls[0].request.url

    def test_missing_gust_column_is_none(self, mocked):
        mocked.add_callback(responses.GET, OPEN_METEO_URL, callback=open_meteo_callback(gusts=False))
        [series] = weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0 + timedelta(hours=1))
        sample = series.at(T0)
        assert sample.gust_mph is None and sample.wind_mph == 8.0

    def test_series_without_gusts_samples_none(self):
        series = weather.HourlySeries(times=(T0,), wind_mph=(5.0,), rain_in_hr=(0.0,), snow_in_hr=(0.0,))
        assert series.at(T0).gust_mph is None

    def test_malformed_payload(self, mocked):
        mocked.add(responses.GET, OPEN_METEO_URL, json={"unexpected": True})
        with pytest.raises(UpstreamUnavailable):
            weather.fetch_hourly_forecasts([(41.0, -87.0)], T0, T0)

    def test_point_count_mismatch(self, mocked):
        mocked.add(responses.GET, OPEN_METEO_URL, json=[])
        with pytest.raises(UpstreamUnavailable):
            weather.fetch_hourly_forecasts([(41.0, -87.0), (42.0, -88.0)], T0, T0)

    def test_empty_points(self, mocked):
        assert weather.fetch_hourly_forecasts([], T0, T0) == []


class TestDownsample:
    def test_keeps_first_and_last(self):
        items = list(range(100))
        picked = downsample(items, 10)
        assert len(picked) == 10 and picked[0] == 0 and picked[-1] == 99

    def test_short_list_unchanged(self):
        assert downsample([1, 2, 3], 10) == [1, 2, 3]


class TestAdvisory:
    """Every advisory sentence names what decided the recommendation."""

    @staticmethod
    def _advisory(*routes):
        from routing.services.osrm import RouteOption
        from routing.services.planner import _advisory
        from routing.services.risk_engine import RouteRiskInput, explain_recommendation, rank_routes

        inputs = [RouteRiskInput(i, dur, miles) for i, (dur, miles) in enumerate(routes)]
        options = {i: RouteOption(i, 1.0, dur, "", ((0, 0), (1, 1))) for i, (dur, _) in enumerate(routes)}
        return _advisory(explain_recommendation(rank_routes(inputs)), options)

    def test_high_miles(self):
        text = self._advisory((100, {"High": 2.0}), (100, {"High": 1.0, "Moderate": 9.0}))
        assert text == "Route B is recommended: ties on Severe miles; fewest High miles (1.0 mi vs 2.0 mi on Route A)."

    def test_average_risk(self):
        text = self._advisory((100, {"Moderate": 10.0}), (100, {"Moderate": 50.0, "Low": 450.0}))
        assert text == ("Route B is recommended: ties on Severe and High miles; lowest average risk "
                        "(0.10 vs 1.00 on Route A).")

    def test_full_tie(self):
        text = self._advisory((100, {"Low": 10.0}), (100, {"Low": 20.0}))
        assert text == "Route A is recommended: ties with Route B on every criterion; listed first by route order."

    def test_unknown_route_listed_as_not_eligible(self):
        text = self._advisory((100, {"Low": 10.0}), (50, {"Unknown": 20.0}))
        assert text == "Route A is recommended: it is the only eligible route. Not eligible: Route B (no weather data)."

    def test_all_unknown(self):
        text = self._advisory((100, {"Unknown": 10.0}))
        assert text.startswith("Weather data is unavailable for every route")


class TestLogSafety:
    def test_fingerprint_is_stable_and_normalized(self):
        from routing.exceptions import fingerprint

        assert fingerprint("Chicago,  IL") == fingerprint(" chicago, il")
        assert fingerprint("Chicago, IL") != fingerprint("Denver, CO")
        assert len(fingerprint("x")) == 12

    def test_location_key_compares_coordinates_by_value(self):
        from routing.serializers import location_key

        assert location_key("40,-100") == location_key("40.00000, -100.0")
        assert location_key("0,-0") == location_key("0.0,0.0")
        assert location_key("40,-100") != location_key("40.0001,-100")
        assert location_key("Chicago,  IL") == location_key("chicago, il")
        assert location_key("40,-100") != location_key("Chicago, IL")
