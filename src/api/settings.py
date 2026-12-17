"""Process configuration for the local application backend."""

from dataclasses import dataclass, field
import os
import secrets
from urllib.parse import urlsplit


DEFAULT_CORS_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
MAX_BODY_BYTES = 1024 * 1024


@dataclass(frozen=True)
class ApiSettings:
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    holdout_signing_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    max_body_bytes: int = MAX_BODY_BYTES

    def __post_init__(self):
        if not 1 <= self.max_body_bytes <= MAX_BODY_BYTES:
            raise ValueError("The API body limit must be positive and at most 1 MiB.")
        if len(self.holdout_signing_key) < 32:
            raise ValueError("The holdout signing key must be at least 32 bytes.")
        for origin in self.cors_origins:
            parsed = urlsplit(origin)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname or "*" in origin
                    or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
                raise ValueError("Configure CORS using exact HTTP(S) origins.")

    @classmethod
    def from_environment(cls):
        origins = os.getenv("PORTFOLIO_API_CORS_ORIGINS")
        key = os.getenv("PORTFOLIO_API_HOLDOUT_KEY")
        return cls(
            cors_origins=DEFAULT_CORS_ORIGINS if origins is None
            else tuple(origin.strip() for origin in origins.split(",") if origin.strip()),
            holdout_signing_key=secrets.token_bytes(32) if key is None else key.encode(),
        )
