"""Tests for the environment helpers in config/env.py and the hardened defaults."""
from __future__ import annotations

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.env import cache_config, load_dotenv, parse_bool


class TestHardenedDefaults:
    def test_tests_run_with_debug_off(self):
        assert settings.DEBUG is False

    def test_default_cache_is_local_memory(self):
        assert settings.CACHES["default"]["BACKEND"].endswith("LocMemCache")


class TestParseBool:
    @pytest.mark.parametrize("raw", ["1", "true", "TRUE", " yes ", "on"])
    def test_true_values(self, raw):
        assert parse_bool("X", raw, default=False) is True

    @pytest.mark.parametrize("raw", ["0", "false", "No", "off", ""])
    def test_false_values(self, raw):
        assert parse_bool("X", raw, default=True) is False

    def test_missing_uses_default(self):
        assert parse_bool("X", None, default=False) is False
        assert parse_bool("X", None, default=True) is True

    def test_typo_is_rejected(self):
        with pytest.raises(ImproperlyConfigured, match="DJANGO_DEBUG"):
            parse_bool("DJANGO_DEBUG", "ture", default=False)


class TestCacheConfig:
    def test_without_redis_uses_local_memory(self):
        assert cache_config(None)["default"]["BACKEND"].endswith("LocMemCache")
        assert cache_config("  ")["default"]["BACKEND"].endswith("LocMemCache")

    @pytest.mark.parametrize("url", ["redis://127.0.0.1:6379/0", "rediss://cache:6380/1", "unix:///run/redis.sock"])
    def test_redis_url_selects_redis_cache(self, url):
        default = cache_config(url)["default"]
        assert default["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
        assert default["LOCATION"] == url
        assert default["KEY_PREFIX"]

    def test_invalid_redis_url_is_rejected(self):
        with pytest.raises(ImproperlyConfigured, match="REDIS_URL"):
            cache_config("http://127.0.0.1:6379")


class TestLoadDotenv:
    def test_loads_values_without_overriding(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text(
            "# comment\n\nDJANGO_DEBUG=true\nexport LOG_LEVEL = DEBUG\n"
            "QUOTED=\"a b\"\nSINGLE='c'\nEMPTY=\nKEEP=from-file\n",
            encoding="utf-8",
        )
        environ = {"KEEP": "from-shell"}
        loaded = load_dotenv(env_file, environ)
        assert environ == {
            "KEEP": "from-shell",
            "DJANGO_DEBUG": "true",
            "LOG_LEVEL": "DEBUG",
            "QUOTED": "a b",
            "SINGLE": "c",
            "EMPTY": "",
        }
        assert "KEEP" not in loaded

    def test_missing_file_is_a_no_op(self, tmp_path):
        environ: dict[str, str] = {}
        assert load_dotenv(tmp_path / "absent.env", environ) == []
        assert environ == {}

    def test_malformed_line_is_rejected(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("NOT A PAIR\n", encoding="utf-8")
        with pytest.raises(ImproperlyConfigured, match="line 1"):
            load_dotenv(env_file, {})
