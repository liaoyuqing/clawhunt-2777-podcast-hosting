"""Application configuration. All configuration and secrets come from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import find_dotenv, load_dotenv

# Local development convenience only: .env is git-ignored and never committed.
load_dotenv(find_dotenv(usecwd=True))

SELF_HOSTED = "self_hosted"
EXTERNAL_HOSTED = "external_hosted"
VALID_HOSTING_MODES = (SELF_HOSTED, EXTERNAL_HOSTED)
DEFAULT_HOSTING_MODE = SELF_HOSTED

PODCAST_ADMIN_ROLE = "podcast_admin"


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing or invalid."""


def _env_str(name: str, default: str | None = None) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip()
    return raw or default


def _env_int(name: str, default: int) -> int:
    raw = _env_str(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数") from exc
    if value <= 0:
        raise ConfigError(f"{name} 必须是正整数")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    db_schema: str
    play_signing_key: str
    play_link_ttl_seconds: int
    audio_cdn_base: str
    mode_cache_ttl_seconds: int
    redis_url: str | None

    @property
    def redis_enabled(self) -> bool:
        return bool(self.redis_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    database_url = _env_str("DATABASE_URL")
    if not database_url:
        raise ConfigError(
            "DATABASE_URL 未配置：请通过环境变量或本地 .env 注入 PostgreSQL 连接串"
        )
    play_signing_key = _env_str("PODCAST_PLAY_SIGNING_KEY")
    if not play_signing_key:
        raise ConfigError(
            "PODCAST_PLAY_SIGNING_KEY 未配置：播放链接签名密钥只从环境变量读取"
        )
    return Settings(
        database_url=database_url,
        db_schema=_env_str("PODCAST_DB_SCHEMA", "public") or "public",
        play_signing_key=play_signing_key,
        play_link_ttl_seconds=_env_int("PODCAST_PLAY_LINK_TTL_SECONDS", 900),
        audio_cdn_base=(_env_str("PODCAST_AUDIO_CDN_BASE", "") or "").rstrip("/"),
        mode_cache_ttl_seconds=_env_int("PODCAST_MODE_CACHE_TTL_SECONDS", 30),
        redis_url=_env_str("REDIS_URL"),
    )


def reset_settings_cache() -> None:
    get_settings.cache_clear()

