"""Validate operator configuration before the backend starts serving requests."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit


DEFAULT_CORS_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
MAX_BODY_BYTES = 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_REQUEST_BODY_TIMEOUT_SECONDS = 5
DEFAULT_ANALYSIS_TIMEOUT_SECONDS = 10
MAX_ANALYSIS_TIMEOUT_SECONDS = 12
_KEY_LINE = re.compile(rb"[0-9a-fA-F]{64}(?:\r?\n)?")


def _key_from_file(filename):
    try:
        path = Path(filename)
        if not path.is_file():
            raise OSError
        with path.open("rb") as handle:
            raw = handle.read(67)
    except (OSError, ValueError):
        raise ValueError("The configured holdout signing key file could not be read.") from None
    if _KEY_LINE.fullmatch(raw) is None:
        raise ValueError("The holdout signing key file must contain exactly 64 hexadecimal characters.")
    return bytes.fromhex(raw.decode("ascii"))


def _validate_origin(origin):
    message = "Configure CORS using exact HTTP(S) origins."
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if (
        parsed.scheme not in ("http", "https") or not parsed.hostname
        or port == 0 or parsed.netloc.endswith(":") or any(character.isspace() for character in origin)
        or any(character in origin for character in "*\\?#") or "@" in parsed.netloc or parsed.path
    ):
        raise ValueError(message)


def _setting_number(name, default, parser):
    try:
        return parser(os.getenv(name, str(default)))
    except ValueError:
        raise ValueError(f"{name} must be numeric.") from None


@dataclass(frozen=True)
class ApiSettings:
    cors_origins: tuple[str, ...] | None = None
    holdout_signing_key: bytes | None = field(default=None, repr=False)
    max_body_bytes: int = MAX_BODY_BYTES
    mode: str = "development"
    analysis_concurrency: int = 2
    analysis_timeout_seconds: float = DEFAULT_ANALYSIS_TIMEOUT_SECONDS
    analysis_rate_per_minute: int = 120

    def __post_init__(self):
        if self.mode not in ("development", "production"):
            raise ValueError("PORTFOLIO_API_MODE must be development or production.")
        if type(self.max_body_bytes) is not int or not 1 <= self.max_body_bytes <= MAX_BODY_BYTES:
            raise ValueError("The API body limit must be positive and at most 1 MiB.")
        if type(self.analysis_concurrency) is not int or not 1 <= self.analysis_concurrency <= 4:
            raise ValueError("PORTFOLIO_API_ANALYSIS_CONCURRENCY must be an integer from 1 to 4.")
        if (type(self.analysis_timeout_seconds) not in (int, float)
                or not 1 <= self.analysis_timeout_seconds <= MAX_ANALYSIS_TIMEOUT_SECONDS):
            raise ValueError(f"PORTFOLIO_API_ANALYSIS_TIMEOUT_SECONDS must be from 1 to {MAX_ANALYSIS_TIMEOUT_SECONDS}.")
        if type(self.analysis_rate_per_minute) is not int or not 1 <= self.analysis_rate_per_minute <= 600:
            raise ValueError("PORTFOLIO_API_ANALYSIS_RATE_PER_MINUTE must be an integer from 1 to 600.")

        key = self.holdout_signing_key
        if self.mode == "production" and (not isinstance(key, bytes) or len(key) != 32):
            raise ValueError("Production requires a persistent 32-byte holdout signing key.")
        if self.mode == "production" and len(set(key)) == 1:
            raise ValueError("Generate a fresh production holdout signing key using a secure random generator.")
        if key is None:
            object.__setattr__(self, "holdout_signing_key", secrets.token_bytes(32))
        elif not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("The holdout signing key must be at least 32 bytes.")

        origins = self.cors_origins
        if origins is None:
            origins = () if self.mode == "production" else DEFAULT_CORS_ORIGINS
            object.__setattr__(self, "cors_origins", origins)
        for origin in origins:
            _validate_origin(origin)

    @classmethod
    def from_environment(cls):
        mode = os.getenv("PORTFOLIO_API_MODE", "development")
        if mode not in ("development", "production"):
            raise ValueError("PORTFOLIO_API_MODE must be development or production.")
        origins = os.getenv("PORTFOLIO_API_CORS_ORIGINS")
        key = os.getenv("PORTFOLIO_API_HOLDOUT_KEY")
        key_file = os.getenv("PORTFOLIO_API_HOLDOUT_KEY_FILE")
        if key is not None and key_file is not None:
            raise ValueError("Configure a single holdout signing key source.")
        if mode == "production" and not key_file:
            raise ValueError("Production requires PORTFOLIO_API_HOLDOUT_KEY_FILE.")
        if key_file is not None:
            signing_key = _key_from_file(key_file)
        else:
            signing_key = key.encode() if key is not None else None
        return cls(
            mode=mode,
            cors_origins=None if origins is None else tuple(s.strip() for s in origins.split(",") if s.strip()),
            holdout_signing_key=signing_key,
            analysis_concurrency=_setting_number("PORTFOLIO_API_ANALYSIS_CONCURRENCY", 2, int),
            analysis_timeout_seconds=_setting_number(
                "PORTFOLIO_API_ANALYSIS_TIMEOUT_SECONDS", DEFAULT_ANALYSIS_TIMEOUT_SECONDS, float,
            ),
            analysis_rate_per_minute=_setting_number("PORTFOLIO_API_ANALYSIS_RATE_PER_MINUTE", 120, int),
        )
