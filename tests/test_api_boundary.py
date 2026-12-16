import asyncio
from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import date, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import quote
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.operational import AnalysisExecutor, LOGGER
from src.api.settings import ApiSettings


PREFIX = "/api/v1"
PORTFOLIO = f"{PREFIX}/portfolio"
JSON_HEADERS = {"Content-Type": "application/json"}
ONE_MIB = 1024 * 1024


class APIBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        client = TestClient(cls.app, raise_server_exceptions=False)
        cls.client = client.__enter__()
        cls.addClassCleanup(client.__exit__, None, None, None)
        dataset = cls.client.get(f"{PREFIX}/datasets/portfolio")
        dataset.raise_for_status()
        cls.portfolio = dataset.json()["request"]

    def assert_error(self, response, status):
        self.assertEqual(response.status_code, status, response.text[:500])
        body = response.json()
        self.assertEqual(set(body), {"error"})
        self.assertEqual(set(body["error"]), {"code", "message", "details"})
        self.assertIsInstance(body["error"]["code"], str)
        self.assertTrue(body["error"]["code"])
        self.assertIsInstance(body["error"]["message"], str)
        self.assertTrue(body["error"]["message"])
        self.assertIsInstance(body["error"]["details"], list)
        self.assertNotIn("Traceback (most recent call last)", response.text)
        return body["error"]

    def test_malformed_duplicate_nonfinite_and_non_utf8_json_are_rejected(self):
        inputs = (
            b'{"weights":',
            b'{"weights":{},"weights":{}}',
            b'{"weights":{"AAA":0.5,"AAA":0.5}}',
            b'{"value":NaN}',
            b'{"value":Infinity}',
            b'{"value":-Infinity}',
            b'{"value":1e309}',
            b'{"value":"\xff"}',
        )
        for body in inputs:
            with self.subTest(body=body):
                self.assert_error(self.client.post(PORTFOLIO, content=body, headers=JSON_HEADERS), 400)

    def test_deep_json_returns_a_controlled_error(self):
        nested = b"[" * 1500 + b"0" + b"]" * 1500
        self.assert_error(self.client.post(PORTFOLIO, content=nested, headers=JSON_HEADERS), 400)

    def test_non_json_and_compressed_request_bodies_are_rejected(self):
        cases = (
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/x-www-form-urlencoded"},
            JSON_HEADERS | {"Content-Encoding": "gzip"},
        )
        for headers in cases:
            with self.subTest(headers=headers):
                self.assert_error(self.client.post(PORTFOLIO, content=b"{}", headers=headers), 415)

    def test_body_limit_applies_to_declared_and_streamed_content(self):
        self.assert_error(
            self.client.post(PORTFOLIO, content=b" " * (ONE_MIB + 1), headers=JSON_HEADERS), 413,
        )

        async def send_without_length():
            async def content():
                for _ in range(3):
                    yield b" " * (ONE_MIB // 2)

            transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.post(PORTFOLIO, content=content(), headers=JSON_HEADERS)

        response = asyncio.run(send_without_length())
        self.assertNotIn("Content-Length", response.request.headers)
        self.assert_error(response, 413)

    def test_pydantic_rejects_wrong_shapes_coercion_and_unknown_fields(self):
        for invalid in ([], 123, "prices"):
            with self.subTest(invalid=invalid):
                self.assert_error(self.client.post(PORTFOLIO, json=invalid), 422)
        for bad_field, bad_value in (("start", "January 3"), ("prices", []),
                                     ("unexpected", "field")):
            with self.subTest(field=bad_field):
                request = self.portfolio | {bad_field: bad_value}
                self.assert_error(self.client.post(PORTFOLIO, json=request), 422)
        for bad_weight in (True, "0.5", -1, None):
            with self.subTest(weight=bad_weight):
                request = copy.deepcopy(self.portfolio)
                ticker = next(iter(request["weights"]))
                request["weights"][ticker] = bad_weight
                self.assert_error(self.client.post(PORTFOLIO, json=request), 422)

    def test_daily_table_observation_and_column_limits_reject_excess_data(self):
        valid = self.portfolio
        daily = valid["prices"]
        dates = [(date(2020, 1, 1) + timedelta(days=offset)).isoformat() for offset in range(1001)]
        rows = {"dates": dates, "columns": {name: [100.0] * len(dates) for name in daily["columns"]}}
        columns = daily["columns"] | {f"EXTRA{index}": [100.0] * len(daily["dates"]) for index in range(25)}
        for prices, field in ((rows, "body.prices.dates"), (daily | {"columns": columns}, "body.prices.columns")):
            with self.subTest(field=field):
                error = self.assert_error(self.client.post(PORTFOLIO, json=valid | {"prices": prices}), 422)
                self.assertIn({"field": field, "type": "too_long"}, error["details"])

    def test_missing_data_and_unknown_routes_use_same_error_envelope(self):
        request = copy.deepcopy(self.portfolio)
        ticker = next(iter(request["weights"]))
        request["prices"]["columns"][ticker][-1] = None
        self.assert_error(self.client.post(PORTFOLIO, json=request), 422)
        self.assert_error(self.client.get(f"{PREFIX}/datasets/unknown-dataset"), 404)
        self.assert_error(self.client.get(PORTFOLIO), 405)

    def test_unexpected_engine_errors_do_not_expose_internal_paths_or_secrets(self):
        private_detail = "/server/private/secret-key.json"
        worker = """
import sys
from unittest.mock import patch
from src.api.operational_worker import main

with patch("src.api.market.get_daily_returns", side_effect=RuntimeError(sys.argv[1])):
    raise SystemExit(main())
"""
        settings = ApiSettings()
        executor = AnalysisExecutor(settings, command=(sys.executable, "-c", worker, private_detail))
        with TestClient(create_app(settings, executor=executor)) as client, self.assertLogs(LOGGER) as logs:
            response = client.post(PORTFOLIO, json=self.portfolio)
        error = self.assert_error(response, 500)
        self.assertEqual(error["code"], "internal_error")
        self.assertEqual(error["details"], [])
        self.assertNotIn(private_detail, response.text)
        self.assertNotIn(private_detail, " ".join(logs.output))
        self.assertTrue(response.headers["X-Request-ID"])

    def test_user_path_and_url_sources_are_rejected_without_reading_or_fetching(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = Path(directory) / "private-sentinel.json"
            sentinel.write_text("DO NOT RETURN THIS CONTENT", encoding="utf-8")
            original_open = Path.open

            def guarded_open(path, *args, **kwargs):
                if path == sentinel:
                    raise AssertionError("The API opened an arbitrary caller-supplied path")
                return original_open(path, *args, **kwargs)

            with patch.object(Path, "open", guarded_open), patch(
                "src.data.yf.download", side_effect=AssertionError("The API fetched external data"),
            ) as download:
                for field, value in (("snapshot", str(sentinel)), ("path", str(sentinel)),
                                     ("url", "https://example.invalid/prices.csv")):
                    with self.subTest(field=field):
                        response = self.client.post(PORTFOLIO, json=self.portfolio | {field: value})
                        self.assert_error(response, 422)
                        self.assertNotIn(str(sentinel), response.text)
                        self.assertNotIn("DO NOT RETURN THIS CONTENT", response.text)
                escaped = quote(f"../{sentinel}", safe="")
                self.assert_error(self.client.get(f"{PREFIX}/datasets/{escaped}"), 404)
                download.assert_not_called()

    def test_concurrent_user_data_is_isolated_and_runs_repeat_deterministically(self):
        first = copy.deepcopy(self.portfolio)
        second = copy.deepcopy(first)
        ticker = next(iter(second["weights"]))
        second["prices"]["columns"][ticker][-1] *= 1.2

        def request(body):
            response = self.client.post(PORTFOLIO, json=body)
            self.assertEqual(response.status_code, 200, response.text[:500])
            return response.json()["results"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            baseline, changed = list(executor.map(request, (first, second)))
        self.assertNotEqual(baseline, changed)
        self.assertEqual(request(first), baseline)
        self.assertEqual(self.client.get(f"{PREFIX}/datasets/portfolio").json()["request"], self.portfolio)

    def test_cors_preflight_only_allows_configured_local_development_origins(self):
        headers = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Content-Type"}
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            with self.subTest(origin=origin):
                result = self.client.options(PORTFOLIO, headers=headers | {"Origin": origin})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.headers.get("Access-Control-Allow-Origin"), origin)
                self.assertNotEqual(result.headers.get("Access-Control-Allow-Credentials"), "true")
        for origin in ("http://localhost:5174", "https://example.invalid"):
            with self.subTest(origin=origin):
                result = self.client.options(PORTFOLIO, headers=headers | {"Origin": origin})
                self.assertEqual(result.status_code, 400)
                self.assertNotIn("Access-Control-Allow-Origin", result.headers)
