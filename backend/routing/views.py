"""Thin HTTP controllers: validate input, delegate to services, wrap the result."""
from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.serializers import RoutePlanRequestSerializer
from routing.services.planner import PlanRequest, plan_routes


def success(data: dict) -> Response:
    return Response({"success": True, "data": data, "error": None})


class HealthView(APIView):
    throttle_classes: list = []

    def get(self, request: Request) -> Response:
        return success({"status": "ok"})


class RoutePlanView(APIView):
    def post(self, request: Request) -> Response:
        serializer = RoutePlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return success(plan_routes(PlanRequest(**serializer.validated_data)))
