"""Domain exceptions and the API-wide error envelope.

Every error response has the shape ``{"success": false, "data": null,
"error": {"code", "message", "details"}}``.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any, Optional

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


class ServiceError(Exception):
    """Base class for failures in the routing service layer."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_error"

    def __init__(
        self,
        message: str,
        details: Optional[dict[str, Any]] = None,
        *,
        log_context: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        # Safe to log: never raw user input such as location text.
        self.log_context = log_context or {}


def fingerprint(text: str) -> str:
    """Short, stable hash of user text so logs can correlate it without storing it."""
    normalized = " ".join((text or "").split()).lower()
    return hashlib.sha256(normalized.encode()).hexdigest()[:12]


class UpstreamUnavailable(ServiceError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_unavailable"


class UpstreamTimeout(ServiceError):
    status_code = status.HTTP_504_GATEWAY_TIMEOUT
    code = "upstream_timeout"


class LocationNotFound(ServiceError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "location_not_found"


class NoRouteFound(ServiceError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "no_route_found"


class InsufficientDistinctRoutes(ServiceError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "insufficient_distinct_routes"


class TooManyCheckpoints(ServiceError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "too_many_checkpoints"


def error_body(code: str, message: str, details: Optional[Any] = None) -> dict[str, Any]:
    return {
        "success": False,
        "data": None,
        "error": {"code": code, "message": message, "details": details or {}},
    }


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Optional[Response]:
    if isinstance(exc, ServiceError):
        # Message and details may echo user input (e.g. a location), so log only safe context.
        logger.warning("Service error %s %s", exc.code, exc.log_context)
        return Response(error_body(exc.code, exc.message, exc.details), status=exc.status_code)

    if isinstance(exc, Http404):
        return Response(error_body("not_found", "Not found."), status=status.HTTP_404_NOT_FOUND)
    if isinstance(exc, PermissionDenied):
        return Response(error_body("permission_denied", "Permission denied."), status=status.HTTP_403_FORBIDDEN)

    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled error while processing request", exc_info=exc)
        return Response(
            error_body("internal_error", "An unexpected error occurred."),
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    if isinstance(exc, ValidationError):
        response.data = error_body("validation_error", "Invalid request.", response.data)
    elif isinstance(exc, APIException):
        detail = response.data.get("detail", str(exc)) if isinstance(response.data, dict) else str(exc)
        response.data = error_body(exc.default_code, str(detail))
    return response


def not_found_view(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    """Django-level 404 (unknown URL) rendered with the API envelope."""
    return JsonResponse(error_body("not_found", "Not found."), status=status.HTTP_404_NOT_FOUND)


def server_error_view(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        error_body("internal_error", "An unexpected error occurred."),
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
