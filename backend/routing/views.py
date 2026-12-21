"""Thin HTTP controllers: validate input, delegate to services, wrap the result."""
from __future__ import annotations

from dataclasses import asdict

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework.throttling import ScopedRateThrottle

from config.version import APP_COMMIT, APP_VERSION
from routing.serializers import PlaceSuggestQuerySerializer, RoutePlanRequestSerializer
from routing.services import places, rules_check
from routing.services.planner import PlanRequest, plan_routes


def success(data: dict) -> Response:
    return Response({"success": True, "data": data, "error": None})


class HealthView(APIView):
    throttle_classes: list = []

    def get(self, request: Request) -> Response:
        return success({"status": "ok", "version": APP_VERSION, "commit": APP_COMMIT})


class RulesCheckView(APIView):
    """The brief's risk, load and recommendation rules run on fixed cases (no outside calls)."""

    def get(self, request: Request) -> Response:
        return success(rules_check.run())


class RoutePlanView(APIView):
    def post(self, request: Request) -> Response:
        serializer = RoutePlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return success(plan_routes(PlanRequest.from_validated(serializer.validated_data)))


class PlaceSuggestView(APIView):
    """Type-ahead suggestions; throttled separately from route planning."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "places"

    def get(self, request: Request) -> Response:
        serializer = PlaceSuggestQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data["q"]
        suggestions = places.suggest(query, serializer.validated_data["limit"])
        return success({"query": query, "suggestions": [asdict(s) for s in suggestions]})
