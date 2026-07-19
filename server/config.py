"""Runtime configuration, read from the environment (or server/.env).

All values have dev-safe defaults so the backend runs with no .env file. The
frontend's OTP page relies on ``OTP_DEV_MODE`` echoing the code back.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

try:
    # Python has no built-in .env loader; do a minimal, dependency-free parse
    # so a server/.env file is honored without python-dotenv.
    _ENV_FILE = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(_ENV_FILE):
        for _line in open(_ENV_FILE, encoding="utf-8"):
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
except OSError:
    pass


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = _env("DATABASE_URL", "sqlite:///" + os.path.join(os.path.dirname(__file__), "server.db"))
    # OTP / auth
    otp_dev_mode: bool = _env_bool("OTP_DEV_MODE", True)
    otp_length: int = _env_int("OTP_LENGTH", 5)
    otp_ttl_seconds: int = _env_int("OTP_TTL_SECONDS", 300)
    otp_max_attempts: int = _env_int("OTP_MAX_ATTEMPTS", 5)
    otp_max_per_hour: int = _env_int("OTP_MAX_PER_HOUR", 5)
    auth_token_ttl_seconds: int = _env_int("AUTH_TOKEN_TTL_SECONDS", 30 * 24 * 3600)
    # Server
    cors_origins: str = _env("CORS_ORIGINS", "http://localhost:5173")
    flask_host: str = _env("FLASK_HOST", "0.0.0.0")
    flask_port: int = _env_int("FLASK_PORT", 8000)
    flask_debug: bool = _env_bool("FLASK_DEBUG", True)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
