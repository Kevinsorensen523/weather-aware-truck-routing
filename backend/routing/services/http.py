"""Shared HTTP helper: timeouts, a generic User-Agent, error mapping and caching."""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Callable, Mapping

import requests
from django.conf import settings
from django.core.cache import cache

from routing.exceptions import UpstreamTimeout, UpstreamUnavailable

logger = logging.getLogger(__name__)


def _config(key: str) -> Any:
    return settings.ROUTING_SERVICES[key]


def service_url(base_key: str, path: str) -> str:
    return f"{_config(base_key).rstrip('/')}/{path.lstrip('/')}"


def _cache_key(namespace: str, url: str, params: Mapping[str, Any]) -> str:
    raw = json.dumps([url, sorted(params.items())], default=str)
    return f"{namespace}:{hashlib.sha256(raw.encode()).hexdigest()}"


def get_json(
    url: str,
    params: Mapping[str, Any],
    *,
    service: str,
    cache_ttl_seconds: int,
    accept_status: tuple[int, ...] = (),
    should_cache: Callable[[Any], bool] = lambda data: True,
    timeout_seconds: float | None = None,
) -> Any:
    """GET ``url`` and return decoded JSON, caching successful responses.

    ``accept_status`` lists non-2xx codes whose JSON body the caller wants to
    inspect itself (e.g. OSRM returns 400 with ``{"code": "NoRoute"}``); such
    responses are returned but never cached.
    """
    return _send_json(
        "GET", url, service=service, cache_key=_cache_key(service, url, params),
        cache_ttl_seconds=cache_ttl_seconds, accept_status=accept_status, should_cache=should_cache,
        timeout_seconds=timeout_seconds, params=params,
    )


def post_json(
    url: str,
    body: Mapping[str, Any],
    *,
    service: str,
    cache_ttl_seconds: int,
    headers: Mapping[str, str] | None = None,
    accept_status: tuple[int, ...] = (),
    timeout_seconds: float | None = None,
) -> Any:
    """POST a JSON ``body`` and return decoded JSON; same errors and caching as ``get_json``.

    The cache key covers the URL and body only, so credentials in ``headers`` never enter it.
    """
    key = _cache_key(service, url, {"body": json.dumps(body, sort_keys=True, default=str)})
    return _send_json(
        "POST", url, service=service, cache_key=key, cache_ttl_seconds=cache_ttl_seconds,
        accept_status=accept_status, timeout_seconds=timeout_seconds, json_body=body, extra_headers=headers,
    )


def _send_json(
    method: str,
    url: str,
    *,
    service: str,
    cache_key: str,
    cache_ttl_seconds: int,
    accept_status: tuple[int, ...] = (),
    should_cache: Callable[[Any], bool] = lambda data: True,
    timeout_seconds: float | None = None,
    params: Mapping[str, Any] | None = None,
    json_body: Mapping[str, Any] | None = None,
    extra_headers: Mapping[str, str] | None = None,
) -> Any:
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    headers = {"User-Agent": _config("HTTP_USER_AGENT"), "Accept": "application/json", **(extra_headers or {})}
    try:
        response = requests.request(
            method, url, params=params, json=json_body, headers=headers,
            timeout=timeout_seconds or _config("HTTP_TIMEOUT_SECONDS"),
        )
    except requests.exceptions.Timeout as exc:
        logger.warning("%s request timed out: %s", service, url)
        raise UpstreamTimeout(f"The {service} service timed out.") from exc
    except requests.exceptions.RequestException as exc:
        # The exception text can include the full query string (user locations), so log its type only.
        logger.warning("%s request failed: %s (%s)", service, url, type(exc).__name__)
        raise UpstreamUnavailable(f"The {service} service is unreachable.") from exc

    accepted = response.ok or response.status_code in accept_status
    if not accepted:
        logger.warning("%s returned HTTP %s for %s", service, response.status_code, url)
        raise UpstreamUnavailable(
            f"The {service} service returned an error.", {"status": response.status_code}
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise UpstreamUnavailable(f"The {service} service returned invalid JSON.") from exc

    if response.ok and should_cache(data):
        cache.set(cache_key, data, cache_ttl_seconds)
    return data
