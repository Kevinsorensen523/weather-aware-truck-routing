"""Request validation for the route-planning endpoint."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from django.utils import timezone as dj_timezone
from rest_framework import serializers

from routing.services.geo_utils import ALLOWED_SAMPLING_INTERVALS_MILES
from routing.services.geocoding import parse_lat_lon

MAX_LOCATION_LENGTH = 200
MIN_LOAD_WEIGHT_LB = 0
MAX_LOAD_WEIGHT_LB = 80_000  # US federal gross vehicle weight limit
DEFAULT_SAMPLING_INTERVAL_MILES = 25
DEPARTURE_PAST_TOLERANCE = timedelta(hours=1)
DEPARTURE_MAX_AHEAD = timedelta(days=7)
COORDINATE_COMPARE_DECIMALS = 5  # about 1 m; finer differences are the same place


MIN_SUGGEST_QUERY_LENGTH = 3
MAX_SUGGEST_QUERY_LENGTH = 100
MAX_SUGGEST_LIMIT = 8
DEFAULT_SUGGEST_LIMIT = 5


def location_key(text: str) -> tuple:
    """Comparable identity of a location input.

    ``"lat,lon"`` inputs compare by value, so ``"40,-100"`` and
    ``"40.0, -100.000"`` are the same place; other text compares
    case-insensitively with whitespace collapsed.
    """
    coords = parse_lat_lon(text)
    if coords is not None:
        return ("coords", round(coords[0], COORDINATE_COMPARE_DECIMALS) + 0.0,
                round(coords[1], COORDINATE_COMPARE_DECIMALS) + 0.0)
    return ("text", " ".join(text.split()).lower())


class PlaceSuggestQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=MIN_SUGGEST_QUERY_LENGTH, max_length=MAX_SUGGEST_QUERY_LENGTH, trim_whitespace=True
    )
    limit = serializers.IntegerField(min_value=1, max_value=MAX_SUGGEST_LIMIT, default=DEFAULT_SUGGEST_LIMIT)


MAX_ROUTE_ID = 2  # routes are numbered 0-2
MAX_CHOSEN_RESTS = 4


class RestPlanSerializer(serializers.Serializer):
    """10-hour rests the driver chooses on one route, by mile from the origin."""

    route_id = serializers.IntegerField(min_value=0, max_value=MAX_ROUTE_ID)
    rest_miles = serializers.ListField(
        child=serializers.FloatField(min_value=0, max_value=10_000),
        min_length=1, max_length=MAX_CHOSEN_RESTS,
    )


class RoutePlanRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=MAX_LOCATION_LENGTH, trim_whitespace=True)
    destination = serializers.CharField(max_length=MAX_LOCATION_LENGTH, trim_whitespace=True)
    departure_datetime = serializers.DateTimeField()
    load_weight_lb = serializers.FloatField(min_value=MIN_LOAD_WEIGHT_LB, max_value=MAX_LOAD_WEIGHT_LB)
    sampling_interval_miles = serializers.ChoiceField(
        choices=ALLOWED_SAMPLING_INTERVALS_MILES, default=DEFAULT_SAMPLING_INTERVAL_MILES
    )
    # Add FMCSA Hours-of-Service stops (30-min break, 10-h rest) to the ETAs.
    rest_breaks = serializers.BooleanField(default=True)
    rest_plan = RestPlanSerializer(required=False, allow_null=True, default=None)

    def validate_departure_datetime(self, value: datetime) -> datetime:
        aware = value if dj_timezone.is_aware(value) else value.replace(tzinfo=timezone.utc)
        aware = aware.astimezone(timezone.utc)
        now = dj_timezone.now()
        if aware < now - DEPARTURE_PAST_TOLERANCE:
            raise serializers.ValidationError("Departure time cannot be in the past.")
        if aware > now + DEPARTURE_MAX_AHEAD:
            raise serializers.ValidationError("Departure time must be within the next 7 days.")
        return aware

    def validate(self, attrs: dict) -> dict:
        if location_key(attrs["origin"]) == location_key(attrs["destination"]):
            raise serializers.ValidationError("Origin and destination must be different.")
        return attrs
