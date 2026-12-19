"""Django settings for the Weather-Aware Truck Routing backend.

All environment-specific values are read from environment variables so no
secret is ever committed. See ``backend/.env.example``.
"""
from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

from config.env import cache_config, load_dotenv, parse_bool

BASE_DIR = Path(__file__).resolve().parent.parent

# Local development convenience: values in backend/.env fill in anything not
# already exported. The real environment always wins; production sets its
# variables through systemd and has no .env file.
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool) -> bool:
    return parse_bool(name, os.environ.get(name), default)


def _env_list(name: str, default: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be a number, got {raw!r}") from exc


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ImproperlyConfigured(f"{name} must be >= {minimum}, got {value}")
    return value


# Off unless explicitly enabled, so a missing variable can never expose debug pages.
DEBUG = _env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is false.")
    # Ephemeral key for local development only; never persisted.
    SECRET_KEY = get_random_secret_key()

ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "corsheaders",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# The API is stateless: no models, no sessions, no database access.
DATABASES: dict = {}

# Optional REDIS_URL: one cache shared by every worker for upstream responses
# and throttle counters. Without it each process keeps its own memory cache.
CACHES = cache_config(os.environ.get("REDIS_URL"))

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

CORS_ALLOWED_ORIGINS = _env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.environ.get("API_THROTTLE_RATE", "30/min"),
        "places": os.environ.get("PLACES_THROTTLE_RATE", "60/min"),
    },
    # Number of trusted reverse proxies in front of the app. 0 = ignore the
    # client-supplied X-Forwarded-For header so it cannot be used to dodge throttling.
    "NUM_PROXIES": int(os.environ.get("NUM_PROXIES", "0")),
    "EXCEPTION_HANDLER": "routing.exceptions.api_exception_handler",
}

# External service configuration (all public, keyless APIs).
ROUTING_SERVICES = {
    "GEOCODING_BASE_URL": os.environ.get(
        "GEOCODING_BASE_URL", "https://nominatim.openstreetmap.org"
    ),
    "GEOCODING_COUNTRY_CODES": os.environ.get("GEOCODING_COUNTRY_CODES", "us"),
    "PLACES_BASE_URL": os.environ.get("PLACES_BASE_URL", "https://photon.komoot.io"),
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    # With a key, routes use the openrouteservice truck profile (height, weight, hazmat).
    "ORS_API_KEY": os.environ.get("ORS_API_KEY", "").strip(),
    "ORS_BASE_URL": os.environ.get("ORS_BASE_URL", "https://api.openrouteservice.org"),
    "OPEN_METEO_BASE_URL": os.environ.get("OPEN_METEO_BASE_URL", "https://api.open-meteo.com"),
    "HTTP_TIMEOUT_SECONDS": _env_float("HTTP_TIMEOUT_SECONDS", 10.0),
    # Upper bound on concurrent Open-Meteo requests per plan (be polite to the public API).
    "WEATHER_MAX_CONCURRENCY": _env_int("WEATHER_MAX_CONCURRENCY", 4),
    # 300 checkpoints ~= 3,000 mi at a 10-mile interval.
    "MAX_CHECKPOINTS_PER_ROUTE": _env_int("MAX_CHECKPOINTS_PER_ROUTE", 300, minimum=2),
    "HTTP_USER_AGENT": os.environ.get("HTTP_USER_AGENT", "weather-aware-truck-routing/1.0"),
    # Official National Weather Service alerts (US only). Supplementary: never changes risk or ranking.
    "NWS_BASE_URL": os.environ.get("NWS_BASE_URL", "https://api.weather.gov"),
    "ALERTS_ENABLED": _env_bool("ALERTS_ENABLED", True),
    "ALERTS_TIMEOUT_SECONDS": _env_float("ALERTS_TIMEOUT_SECONDS", 5.0),
    "ALERTS_MAX_CONCURRENCY": _env_int("ALERTS_MAX_CONCURRENCY", 6),
    # The public OSRM server uses a car profile; ETAs cap every stretch at this truck speed.
    "TRUCK_MAX_SPEED_MPH": _env_float("TRUCK_MAX_SPEED_MPH", 65.0),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "loggers": {
        "routing": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
    },
}
