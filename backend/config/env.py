"""Environment helpers used by ``config.settings``.

Kept separate from the settings module so they can be unit-tested without
re-importing Django settings.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, MutableMapping, Optional

from django.core.exceptions import ImproperlyConfigured

TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
FALSE_VALUES = frozenset({"0", "false", "no", "off", ""})
DEFAULT_CACHE_TIMEOUT_SECONDS = 900
LOCAL_CACHE_LOCATION = "weather-aware-truck-routing"
REDIS_KEY_PREFIX = "wtr"


def load_dotenv(path: Path, environ: Optional[MutableMapping[str, str]] = None) -> list[str]:
    """Load ``KEY=VALUE`` lines from ``path`` into ``environ`` without overriding.

    Variables already set in the real environment always win. Blank lines and
    ``#`` comments are skipped; matching single or double quotes around a value
    are removed. Returns the names that were set. A missing file is a no-op.
    """
    target = os.environ if environ is None else environ
    if not path.is_file():
        return []
    loaded = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not name.isidentifier():
            raise ImproperlyConfigured(f"{path.name} line {line_number}: expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if name not in target:
            target[name] = value
            loaded.append(name)
    return loaded


def parse_bool(name: str, raw: Optional[str], default: bool) -> bool:
    """Strict boolean parsing: a typo must not silently enable or disable a setting."""
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in TRUE_VALUES:
        return True
    if value in FALSE_VALUES:
        return False
    raise ImproperlyConfigured(f"{name} must be true or false, got {raw!r}")


def cache_config(redis_url: Optional[str]) -> dict[str, Any]:
    """Shared Redis cache when ``redis_url`` is set, else per-process memory.

    The cache backs both upstream-response caching and DRF throttling, so a
    shared cache makes rate limits hold across gunicorn workers.
    """
    url = (redis_url or "").strip()
    if not url:
        return {
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": LOCAL_CACHE_LOCATION,
                "TIMEOUT": DEFAULT_CACHE_TIMEOUT_SECONDS,
            }
        }
    if not url.startswith(("redis://", "rediss://", "unix://")):
        raise ImproperlyConfigured("REDIS_URL must start with redis://, rediss:// or unix://")
    return {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": url,
            "TIMEOUT": DEFAULT_CACHE_TIMEOUT_SECONDS,
            "KEY_PREFIX": REDIS_KEY_PREFIX,
        }
    }
