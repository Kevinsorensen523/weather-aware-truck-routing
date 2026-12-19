"""Tests for place autocomplete: GET /api/places/suggest/ (Photon fully mocked)."""
from __future__ import annotations

import pytest
import requests
import responses
from rest_framework.test import APIClient

from routing.exceptions import UpstreamTimeout
from routing.services import places
from routing.services.places import PlaceSuggestion

PHOTON_URL = "https://photon.komoot.io/api/"
SUGGEST_URL = "/api/places/suggest/"


def feature(name, lon, lat, **props):
    base = {"name": name, "country": "United States", "countrycode": "US", "type": "city"}
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": base | props}


CHICAGO = feature("Chicago", -87.6244212, 41.8755616, state="Illinois", county="Cook County")
CHICO = feature("Chico", -121.8374777, 39.7284945, state="California")
WAREHOUSE = feature("Acme Depot", -87.7, 41.8, type="house", street="W 47th St", housenumber="4700",
                    city="Chicago", state="Illinois", postcode="60632")
TORONTO = feature("Toronto", -79.38, 43.65, country="Canada", countrycode="CA", state="Ontario")


@pytest.fixture
def client():
    return APIClient()


def photon(mocked, features, status=200):
    mocked.add(responses.GET, PHOTON_URL, json={"type": "FeatureCollection", "features": features},
               status=status)


class TestSuggestService:
    def test_parses_and_labels(self, mocked):
        photon(mocked, [CHICAGO, WAREHOUSE])
        result = places.suggest("Chic", limit=5)
        assert result[0] == PlaceSuggestion(
            label="Chicago, Illinois, United States", name="Chicago", city="Chicago", state="Illinois",
            country="United States", lat=41.8755616, lon=-87.6244212, type="city",
        )
        assert result[1].label == "Acme Depot, 4700 W 47th St, Chicago, Illinois 60632, United States"
        assert result[1].city == "Chicago"

    def test_sends_expected_query(self, mocked):
        photon(mocked, [CHICAGO])
        places.suggest("  Chic  ", limit=3)
        url = mocked.calls[0].request.url
        assert "q=chic" in url and "countrycode=us" in url and "lang=en" in url
        assert "limit=" in url
        assert mocked.calls[0].request.headers["User-Agent"].startswith("weather-aware-truck-routing")

    def test_filters_non_us_and_respects_limit(self, mocked):
        photon(mocked, [TORONTO, CHICAGO, CHICO, WAREHOUSE])
        result = places.suggest("chi", limit=2)
        assert [s.name for s in result] == ["Chicago", "Chico"]

    def test_deduplicates_labels(self, mocked):
        photon(mocked, [CHICAGO, CHICAGO, CHICO])
        assert [s.name for s in places.suggest("chi", limit=5)] == ["Chicago", "Chico"]

    def test_deduplicates_same_location_with_different_labels(self, mocked):
        twin = feature("Chicago", -87.62442, 41.87556, state="Illinois", county="Cook")
        photon(mocked, [CHICAGO, twin])
        assert len(places.suggest("chic", limit=5)) == 1

    def test_prefix_and_city_matches_rank_first(self, mocked):
        street = feature("Chicago Avenue", -87.7, 41.9, type="street", city="Evanston", state="Illinois")
        photon(mocked, [WAREHOUSE, street, CHICAGO])
        assert [s.name for s in places.suggest("chicago", limit=5)] == ["Chicago", "Chicago Avenue", "Acme Depot"]

    def test_missing_metadata_is_null(self, mocked):
        bare = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-100.0, 40.0]},
                "properties": {"name": "Somewhere", "countrycode": "US"}}
        photon(mocked, [bare])
        [result] = places.suggest("some", limit=5)
        assert result.city is None and result.state is None and result.type is None
        assert result.label == "Somewhere"

    def test_skips_malformed_features(self, mocked):
        broken = {"type": "Feature", "geometry": {"coordinates": ["x"]}, "properties": {"countrycode": "US"}}
        photon(mocked, [broken, CHICAGO])
        assert [s.name for s in places.suggest("chi", limit=5)] == ["Chicago"]

    def test_results_are_cached_by_normalized_query(self, mocked):
        photon(mocked, [CHICAGO])
        places.suggest("Chic", limit=5)
        places.suggest("  chic ", limit=5)
        assert len(mocked.calls) == 1

    def test_empty_results_are_not_cached(self, mocked):
        photon(mocked, [])
        assert places.suggest("zzzq", limit=5) == ()
        places.suggest("zzzq", limit=5)
        assert len(mocked.calls) == 2

    def test_timeout(self, mocked):
        mocked.add(responses.GET, PHOTON_URL, body=requests.exceptions.ReadTimeout("slow"))
        with pytest.raises(UpstreamTimeout):
            places.suggest("chic", limit=5)

    def test_unexpected_payload_returns_nothing(self, mocked):
        mocked.add(responses.GET, PHOTON_URL, json={"unexpected": True})
        assert places.suggest("chic", limit=5) == ()


class TestSuggestApi:
    def test_success_envelope(self, client, mocked):
        photon(mocked, [CHICAGO])
        res = client.get(SUGGEST_URL, {"q": "chic"})
        assert res.status_code == 200
        body = res.json()
        assert body["success"] is True and body["error"] is None
        assert body["data"]["query"] == "chic"
        assert body["data"]["suggestions"] == [{
            "label": "Chicago, Illinois, United States", "name": "Chicago", "city": "Chicago",
            "state": "Illinois", "country": "United States", "lat": 41.8755616, "lon": -87.6244212,
            "type": "city",
        }]

    def test_no_matches_is_empty_list(self, client, mocked):
        photon(mocked, [])
        res = client.get(SUGGEST_URL, {"q": "qwxzz"})
        assert res.status_code == 200
        assert res.json()["data"]["suggestions"] == []

    def test_limit_param(self, client, mocked):
        photon(mocked, [CHICAGO, CHICO, WAREHOUSE])
        res = client.get(SUGGEST_URL, {"q": "chi", "limit": 1})
        assert len(res.json()["data"]["suggestions"]) == 1

    @pytest.mark.parametrize("params, field", [
        ({"q": "ch"}, "q"), ({"q": "   "}, "q"), ({}, "q"), ({"q": "x" * 101}, "q"),
        ({"q": "chic", "limit": 0}, "limit"), ({"q": "chic", "limit": 9}, "limit"),
        ({"q": "chic", "limit": "abc"}, "limit"),
    ])
    def test_validation(self, client, params, field):
        res = client.get(SUGGEST_URL, params)
        assert res.status_code == 400
        body = res.json()
        assert body["error"]["code"] == "validation_error"
        assert field in body["error"]["details"]

    def test_upstream_error(self, client, mocked):
        photon(mocked, [], status=503)
        res = client.get(SUGGEST_URL, {"q": "chic"})
        assert res.status_code == 502
        assert res.json()["error"]["code"] == "upstream_unavailable"

    @staticmethod
    def _rates(monkeypatch, anon, places_rate):
        from rest_framework.throttling import SimpleRateThrottle
        monkeypatch.setattr(SimpleRateThrottle, "THROTTLE_RATES", {"anon": anon, "places": places_rate})

    def test_has_own_throttle_scope(self, client, mocked, monkeypatch):
        self._rates(monkeypatch, "1000/min", "2/min")
        photon(mocked, [CHICAGO])
        codes = [client.get(SUGGEST_URL, {"q": "chic"}).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
        throttled = client.get(SUGGEST_URL, {"q": "chic"})
        assert throttled.json()["error"]["code"] == "throttled"
        assert int(throttled["Retry-After"]) > 0

    def test_throttle_is_independent_from_route_planning(self, client, mocked, monkeypatch):
        self._rates(monkeypatch, "1/min", "100/min")
        photon(mocked, [CHICAGO])
        codes = [client.get(SUGGEST_URL, {"q": "chic"}).status_code for _ in range(3)]
        assert codes == [200, 200, 200]

    def test_selected_coordinates_round_trip_into_plan(self, client):
        from routing.services.geocoding import geocode
        location = geocode("41.8755616,-87.6244212")
        assert (location.lat, location.lon) == (41.8755616, -87.6244212)

    def test_post_not_allowed(self, client):
        assert client.post(SUGGEST_URL, {"q": "chic"}, format="json").status_code == 405
