"""Place autocomplete via Photon (komoot, OpenStreetMap data).

Nominatim's usage policy forbids autocomplete on its public API, so type-ahead
uses Photon, which is built for it. Results are US-only, de-duplicated by
location, and re-ranked so name-prefix matches and cities come first.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from routing.services.http import get_json, service_url

SUGGEST_CACHE_TTL_SECONDS = 24 * 60 * 60
COUNTRY_CODE = "US"
# Photon is asked for extra results because non-US and duplicate hits are dropped.
UPSTREAM_OVERFETCH = 3
UPSTREAM_MAX_LIMIT = 20
DEDUPE_DECIMALS = 3  # ~110 m: the same place returned twice collapses into one
_TYPE_RANK = {"city": 0, "house": 1, "street": 2, "locality": 3, "district": 3, "county": 4}
_DEFAULT_TYPE_RANK = 5


@dataclass(frozen=True)
class PlaceSuggestion:
    label: str
    name: Optional[str]
    city: Optional[str]
    state: Optional[str]
    country: Optional[str]
    lat: float
    lon: float
    type: Optional[str]


def normalize_query(query: str) -> str:
    return " ".join(query.split()).lower()


def _text(props: dict, key: str) -> Optional[str]:
    value = props.get(key)
    return str(value).strip() or None if value is not None else None


def _label(props: dict) -> str:
    name = _text(props, "name")
    street = " ".join(p for p in (_text(props, "housenumber"), _text(props, "street")) if p) or None
    city = _text(props, "city")
    state = _text(props, "state")
    postcode = _text(props, "postcode")
    state_part = " ".join(p for p in (state, postcode) if p) or None
    parts: list[str] = []
    for part in (name, street, city, state_part, _text(props, "country")):
        if part and part not in parts:
            parts.append(part)
    return ", ".join(parts)


def _parse(feature: Any) -> Optional[PlaceSuggestion]:
    try:
        props = feature["properties"]
        lon, lat = (float(v) for v in feature["geometry"]["coordinates"][:2])
    except (KeyError, TypeError, ValueError):
        return None
    if str(props.get("countrycode", "")).upper() != COUNTRY_CODE:
        return None
    label = _label(props)
    if not label:
        return None
    place_type = _text(props, "type")
    name = _text(props, "name")
    city = _text(props, "city") or (name if place_type == "city" else None)
    return PlaceSuggestion(
        label=label, name=name, city=city, state=_text(props, "state"),
        country=_text(props, "country"), lat=lat, lon=lon, type=place_type,
    )


def _rank(suggestion: PlaceSuggestion, query: str) -> tuple[int, int]:
    prefix = 0 if (suggestion.name or suggestion.label).lower().startswith(query) else 1
    return prefix, _TYPE_RANK.get(suggestion.type or "", _DEFAULT_TYPE_RANK)


def _dedupe(suggestions: list[PlaceSuggestion]) -> list[PlaceSuggestion]:
    seen_labels: set[str] = set()
    seen_points: set[tuple[float, float]] = set()
    unique = []
    for s in suggestions:
        point = (round(s.lat, DEDUPE_DECIMALS), round(s.lon, DEDUPE_DECIMALS))
        if s.label in seen_labels or point in seen_points:
            continue
        seen_labels.add(s.label)
        seen_points.add(point)
        unique.append(s)
    return unique


def suggest(query: str, limit: int) -> tuple[PlaceSuggestion, ...]:
    normalized = normalize_query(query)
    data = get_json(
        service_url("PLACES_BASE_URL", "/api/"),
        {
            "q": normalized,
            "limit": min(limit * UPSTREAM_OVERFETCH, UPSTREAM_MAX_LIMIT),
            "lang": "en",
            "countrycode": COUNTRY_CODE.lower(),
        },
        service="places",
        cache_ttl_seconds=SUGGEST_CACHE_TTL_SECONDS,
        should_cache=lambda payload: isinstance(payload, dict) and bool(payload.get("features")),
    )
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        return ()
    parsed = [s for s in (_parse(f) for f in features) if s is not None]
    ordered = sorted(_dedupe(parsed), key=lambda s: _rank(s, normalized))
    return tuple(ordered[:limit])
