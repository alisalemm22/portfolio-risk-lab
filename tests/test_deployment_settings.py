"""Deployment configuration and persistent signed freeze regressions."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.settings import DEFAULT_CORS_ORIGINS, MAX_BODY_BYTES, ApiSettings
from src.api.strategies import strategy_holdout_demo_prices


PREFIX = "/api/v1"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class DeploymentSettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.key_file = Path(temporary) / "test-configuration-fixture.key"

    def settings(self, **environment):
        with patch.dict("os.environ", environment, clear=True):
            return ApiSettings.from_environment()

    def production(self, **environment):
        return self.settings(**({
            "PORTFOLIO_API_MODE": "production",
            "PORTFOLIO_API_HOLDOUT_KEY_FILE": str(self.key_file),
        } | environment))

    def test_development_generates_distinct_ephemeral_keys_and_exact_cors_defaults(self):
        first, second = self.settings(), self.settings()
        self.assertEqual(first.mode, "development")
        self.assertEqual(len(first.holdout_signing_key), 32)
        self.assertNotEqual(first.holdout_signing_key, second.holdout_signing_key)
        self.assertEqual(first.cors_origins, DEFAULT_CORS_ORIGINS)
        self.assertEqual(first.max_body_bytes, MAX_BODY_BYTES)

    def test_production_requires_a_secret_file_and_rejects_ambiguous_sources(self):
        supplied = "legacy local key fixture " * 2
        with self.assertRaisesRegex(ValueError, "requires PORTFOLIO_API_HOLDOUT_KEY_FILE"):
            self.settings(PORTFOLIO_API_MODE="production")
        with self.assertRaisesRegex(ValueError, "requires PORTFOLIO_API_HOLDOUT_KEY_FILE"):
            self.settings(PORTFOLIO_API_MODE="production", PORTFOLIO_API_HOLDOUT_KEY=supplied)
        with self.assertRaisesRegex(ValueError, "single holdout signing key source"):
            self.production(PORTFOLIO_API_HOLDOUT_KEY=supplied)
        with self.assertRaisesRegex(ValueError, "persistent 32-byte"):
            ApiSettings(mode="production")
        self.assertEqual(self.settings(PORTFOLIO_API_HOLDOUT_KEY=supplied).holdout_signing_key, supplied.encode())

    def test_unreadable_or_invalid_key_files_are_rejected_without_sensitive_details(self):
        with self.assertRaisesRegex(ValueError, "could not be read") as missing:
            self.production()
        self.assertNotIn(str(self.key_file), str(missing.exception))
        self.key_file.mkdir()
        with self.assertRaisesRegex(ValueError, "could not be read"):
            self.production()
        self.key_file.rmdir()

        for bad_contents in (b"", b"secret-encoding-is-invalid!", b"a" * 63, b"b" * 65, b"c" * 64 + b"\n\n"):
            with self.subTest(length=len(bad_contents)):
                self.key_file.write_bytes(bad_contents)
                with self.assertRaisesRegex(ValueError, "64 hexadecimal characters") as invalid:
                    self.production()
                self.assertNotIn(str(self.key_file), str(invalid.exception))
                if bad_contents:
                    self.assertNotIn(bad_contents.decode("ascii"), str(invalid.exception))
        self.key_file.write_bytes(b"0" * 64 + b"\n")
        with self.assertRaisesRegex(ValueError, "secure random generator"):
            self.production()

    def test_configured_key_is_stable_and_omitted_from_representation(self):
        key = sha256(b"reproducible unit-test key").digest()
        self.key_file.write_bytes(key.hex().upper().encode() + b"\r\n")
        first, second = self.production(), self.production()
        self.assertEqual(first.mode, "production")
        self.assertEqual(first.holdout_signing_key, key)
        self.assertEqual(second.holdout_signing_key, key)
        self.assertNotIn(key.hex(), repr(first).lower())
        self.assertNotIn("holdout_signing_key", repr(first))
        self.assertEqual(first.cors_origins, ())

    def test_rejects_out_of_range_operational_settings(self):
        invalid_configurations = {
            "PORTFOLIO_API_MODE": ("invalid",),
            "PORTFOLIO_API_ANALYSIS_CONCURRENCY": ("0", "5", "2.5"),
            "PORTFOLIO_API_ANALYSIS_TIMEOUT_SECONDS": ("0", "12.1", "nan", "inf"),
            "PORTFOLIO_API_ANALYSIS_RATE_PER_MINUTE": ("0", "601", "source-value-must-not-leak"),
        }
        for setting, values in invalid_configurations.items():
            for value in values:
                with self.subTest(setting=setting, value=value):
                    with self.assertRaisesRegex(ValueError, setting) as invalid:
                        self.settings(**{setting: value})
                    self.assertNotIn("source-value-must-not-leak", str(invalid.exception))
        configured = self.settings(
            PORTFOLIO_API_ANALYSIS_CONCURRENCY="4",
            PORTFOLIO_API_ANALYSIS_TIMEOUT_SECONDS="7.5",
            PORTFOLIO_API_ANALYSIS_RATE_PER_MINUTE="100",
        )
        self.assertEqual(configured.analysis_concurrency, 4)
        self.assertEqual(configured.analysis_timeout_seconds, 7.5)
        self.assertEqual(configured.analysis_rate_per_minute, 100)

    def test_cors_only_accepts_explicit_origins(self):
        for origin in ("*", "ftp://example.net", "https://*.example.net", "https://example.net/",
                       "https://user:pass@example.net", "https://example.net:90000", "https://example.net#"):
            with self.subTest(origin=origin):
                with self.assertRaisesRegex(ValueError, r"exact HTTP\(S\) origins"):
                    self.settings(PORTFOLIO_API_CORS_ORIGINS=origin)
        settings = self.settings(PORTFOLIO_API_CORS_ORIGINS="https://demo.example.net,http://[::1]:8501")
        self.assertEqual(settings.cors_origins, ("https://demo.example.net", "http://[::1]:8501"))

    def test_frozen_holdout_survives_fresh_app_with_same_key_and_fails_after_rotation(self):
        self.key_file.write_text(sha256(b"initial test fixture").hexdigest() + "\n", encoding="ascii")
        with TestClient(create_app(self.production())) as first:
            development = first.get(f"{PREFIX}/datasets/reliability-v1").json()["request"]
            response = first.post(f"{PREFIX}/strategy/walk-forward/development", json=development)
            self.assertEqual(response.status_code, 200)
            frozen = response.json()["results"]
            request = {
                "development": development,
                "freeze_token": frozen["freeze_token"],
                "holdout_prices": strategy_holdout_demo_prices(FIXTURES),
            }

        endpoint = f"{PREFIX}/strategy/walk-forward/holdout"
        with TestClient(create_app(self.production())) as restarted:
            scored = restarted.post(endpoint, json=request)
            self.assertEqual(scored.status_code, 200)
            self.assertEqual(scored.json()["results"]["selected"], frozen["frozen"]["selected"])
            self.assertNotIn(request["freeze_token"], scored.text)

        self.key_file.write_text(sha256(b"replacement test fixture").hexdigest() + "\n", encoding="ascii")
        with TestClient(create_app(self.production())) as rotated:
            rejected = rotated.post(endpoint, json=request)
            self.assertEqual(rejected.status_code, 422)
            self.assertNotIn(request["freeze_token"], rejected.text)
