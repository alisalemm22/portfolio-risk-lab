import csv
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

from src.dashboard.client import ApiClient, ApiError
from src.dashboard.data_io import csv_bytes, read_upload, report_json, template_bytes, validate_request
from src.dashboard.visuals import basis_points, money, number, percent


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def analysis_report():
    return {
        "results": {"sharpe_ratio": None},
        "assumptions": {"currency": "USD"},
        "coverage": {"status": "validated"},
        "warnings": [],
        "experiment": {},
        "reproducibility": {},
        "application_version": "0.5.0",
    }


class ApiClientTests(unittest.TestCase):
    def client(self, handler):
        return ApiClient(base_url="http://127.0.0.1:8765", transport=httpx.MockTransport(handler))

    def test_uses_only_the_versioned_backend_and_preserves_json_body(self):
        calls = []

        def local_backend(request):
            calls.append((request.method, request.url, request.content))
            if request.url.path.endswith("/health"):
                return httpx.Response(200, json={"status": "ok", "application_version": "0.5.0"})
            return httpx.Response(200, json=analysis_report())

        client = self.client(local_backend)
        self.assertEqual(client.health()["status"], "ok")
        self.assertEqual(client.demo("portfolio"), analysis_report())
        self.assertEqual(client.analyze("/portfolio", {"weights": {"AAA": 1}}), analysis_report())
        self.assertEqual([(method, url.path) for method, url, _ in calls], [
            ("GET", "/api/v1/health"), ("POST", "/api/v1/datasets/portfolio/run"),
            ("POST", "/api/v1/portfolio"),
        ])
        self.assertTrue(all(url.host == "127.0.0.1" and url.port == 8765 for _, url, _ in calls))
        self.assertEqual(json.loads(calls[-1][-1]), {"weights": {"AAA": 1}})

    def test_unknown_paths_and_dataset_slugs_cannot_select_a_remote_request(self):
        def unexpected(_request):
            self.fail("Unapproved route reached the API transport")

        client = self.client(unexpected)
        for route in ("http://example.test/api/v1/health", "//example.test/health",
                      "/portfolio?url=https://example.test/", "/../health", "/unknown"):
            with self.subTest(route=route), self.assertRaises((ApiError, ValueError)):
                client.analyze(route, {})
        for slug in ("../health", "https://example.test/path", "portfolio?file=/private"):
            with self.subTest(slug=slug), self.assertRaises((ApiError, ValueError)):
                client.dataset(slug)

    def test_redirects_are_not_followed(self):
        calls = []

        def redirect(request):
            calls.append(request.url)
            return httpx.Response(307, headers={"location": "http://example.test/other"})

        with self.assertRaises(ApiError):
            self.client(redirect).health()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].host, "127.0.0.1")

    def test_timeout_and_network_error_are_controlled_without_internal_details(self):
        for exception_type in (httpx.ReadTimeout, httpx.ConnectError):
            def failing(request):
                raise exception_type("private network destination or local stack detail", request=request)

            with self.subTest(error=exception_type), self.assertRaises(ApiError) as caught:
                self.client(failing).health()
            self.assertNotIn("private network destination", str(caught.exception))

    def test_malformed_and_nonobject_success_responses_fail_cleanly(self):
        for response in (
            httpx.Response(200, text="not JSON", headers={"content-type": "application/json"}),
            httpx.Response(200, json=[1, 2]),
            httpx.Response(200, json={"results": {}}),
            httpx.Response(200, json=analysis_report() | {"warnings": "not a list"}),
        ):
            with self.subTest(content=response.text), self.assertRaises(ApiError):
                self.client(lambda _request: response).analyze("/portfolio", {})

    def test_operational_errors_explain_recovery_without_echoing_sensitive_messages(self):
        marker = "private response and signing data"
        for status, code, expected in (
            (422, "invalid_holdout_freeze", "Rerun development"),
            (429, "analysis_rate_limited", "rate limit"),
            (503, "analysis_overloaded", "analysis capacity"),
            (503, "analysis_worker_failed", "worker stopped"),
            (504, "analysis_timeout", "execution deadline"),
        ):
            calls = []

            def status_response(request):
                calls.append(request)
                return httpx.Response(
                    status, json={"error": {"code": code, "message": marker}},
                    headers={"X-Request-ID": "a" * 32},
                )

            with self.subTest(status=status, code=code), self.assertRaises(ApiError) as caught:
                self.client(status_response).analyze("/portfolio", {})
            self.assertEqual(len(calls), 1)
            self.assertIn(expected, str(caught.exception))
            self.assertIn("a" * 32, str(caught.exception))
            self.assertNotIn(marker, str(caught.exception))

    def test_interrupted_connection_and_untrusted_request_identifier_are_safe(self):
        def interrupted(request):
            raise httpx.RemoteProtocolError("private server data", request=request)

        with self.assertRaisesRegex(ApiError, "interrupted") as caught:
            self.client(interrupted).analyze("/portfolio", {})
        self.assertEqual(caught.exception.code, "backend_unavailable")
        self.assertNotIn("private server data", str(caught.exception))
        failing = httpx.Response(504, headers={"X-Request-ID": "private server data"})
        with self.assertRaises(ApiError) as caught:
            self.client(lambda _request: failing).analyze("/portfolio", {})
        self.assertNotIn("private server data", str(caught.exception))

    def test_payload_and_stream_limits_are_enforced(self):
        def unexpected(_request):
            self.fail("Oversized or nonfinite payload reached the API transport")

        client = self.client(unexpected)
        with patch("src.dashboard.client.MAX_BODY_BYTES", 20), self.assertRaisesRegex(ApiError, "allowed size"):
            client.analyze("/portfolio", {"weights": {"AAA": 0.5, "BBB": 0.5}})
        with self.assertRaisesRegex(ApiError, "finite JSON"):
            client.analyze("/portfolio", {"weights": {"AAA": float("inf")}})

        class ChunkedBody(httpx.SyncByteStream):
            def __iter__(self):
                yield b"1234"
                yield b"5678"

        with patch("src.dashboard.client.MAX_RESPONSE_BYTES", 7):
            for headers, stream in (
                ({"content-length": "99"}, ChunkedBody()), ({}, ChunkedBody()),
            ):
                with self.subTest(headers=headers), self.assertRaisesRegex(ApiError, "allowed size"):
                    self.client(lambda _request: httpx.Response(
                        200, headers=headers | {"content-type": "application/json"}, stream=stream,
                    )).health()

    def test_backend_failure_uses_a_controlled_error(self):
        for response in (
            httpx.Response(422, json={"error": {"code": "invalid_financial_input",
                                              "message": "Invalid financial input.", "details": []}}),
            httpx.Response(502, text="Untrusted upstream server stack trace."),
        ):
            with self.subTest(status=response.status_code), self.assertRaises(ApiError) as caught:
                self.client(lambda _request: response).analyze("/portfolio", {})
            self.assertNotIn("Untrusted upstream server stack trace", str(caught.exception))


class DataIOTests(unittest.TestCase):
    def test_csv_upload_creates_in_memory_daily_table_without_filling_gaps(self):
        uploaded = b"\xef\xbb\xbfDate,AAA,BBB\r\n2024-01-02,100.50,\r\n2024-01-03,101,99\r\n"
        table = read_upload(uploaded, "table")
        self.assertEqual(table, {
            "dates": ["2024-01-02", "2024-01-03"],
            "columns": {"AAA": [100.5, 101.0], "BBB": [None, 99.0]},
        })

    def test_invalid_csv_duplicates_nonfinite_ragged_rows_and_utf8(self):
        cases = (
            b"Date,AAA,AAA\n2024-01-02,1,2\n",
            b"Date,AAA\n2024-01-02,NaN\n",
            b"Date,AAA\n2024-01-02,Infinity\n",
            b"Date,AAA,BBB\n2024-01-02,1\n",
            b"Date,AAA\n2024-01-02,\xff\n",
        )
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                read_upload(payload, "table")

    def test_upload_byte_limit_and_csv_dimensions_are_checked(self):
        with patch("src.dashboard.data_io.MAX_UPLOAD_BYTES", 4), self.assertRaisesRegex(ValueError, "size limit"):
            read_upload(b"\xff" * 5, "table")
        with patch("src.dashboard.data_io.MAX_OBSERVATIONS", 1), self.assertRaisesRegex(ValueError, "row limit"):
            read_upload(b"Date,AAA\n2024-01-02,100\n2024-01-03,101\n", "table")
        with patch("src.dashboard.data_io.MAX_SERIES", 1), self.assertRaisesRegex(ValueError, "column limit"):
            read_upload(b"Date,AAA,BBB\n2024-01-02,100,99\n", "table")

    def test_calendar_and_holdings_templates_can_round_trip_through_local_upload(self):
        sessions = read_upload(template_bytes("calendar"), "calendar")
        self.assertTrue(sessions)
        self.assertTrue(all(isinstance(session, str) for session in sessions))
        self.assertEqual(sessions, sorted(set(sessions)))
        rows = read_upload((FIXTURES / "etf_v1_holdings.csv").read_bytes(), "holdings")
        self.assertTrue(rows)
        self.assertIsInstance(rows[0]["weight"], (int, float))
        self.assertIsInstance(rows[0]["fund_id"], str)

    def test_strict_json_upload_rejects_ambiguous_keys_and_nonfinite_values(self):
        self.assertEqual(read_upload(b'{"weights":{"AAA":1}}', "request_json"), {"weights": {"AAA": 1}})
        for payload in (b'{"weights":{"AAA":1,"AAA":0}}', b'{"AAA":NaN}', b'{"AAA":1e999}', b"[]"):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                read_upload(payload, "request_json")
        deep = b'{"weights":' + b"[" * 100 + b"0" + b"]" * 100 + b"}"
        with self.assertRaisesRegex(ValueError, "nesting limit"):
            read_upload(deep, "request_json")

    def test_portfolio_template_validates_and_rejects_path_like_extra_fields(self):
        template = read_upload(template_bytes("request_json", path="/portfolio"), "request_json")
        request = validate_request("/portfolio", template)
        self.assertIn("prices", request)
        self.assertTrue(request["prices"]["dates"])
        with self.assertRaises(ValueError):
            validate_request("/portfolio", template | {"snapshot": "../private.csv"})
        with self.assertRaises(ValueError):
            validate_request("https://example.test/portfolio", template)

    def test_csv_export_escapes_formula_strings_but_preserves_negative_numbers(self):
        labels = ["=1+1", "+SUM(1,2)", "-untrusted", "@SUM(1,2)", "\t=1+1", "\n=1+1", " \r=1+1"]
        rows = [{"label": label, "change": -12.5} for label in labels] + [{"label": "AAPL", "change": 0}]
        output = list(csv.DictReader(io.StringIO(csv_bytes(rows).decode("utf-8-sig"))))
        for row in output[:-1]:
            self.assertTrue(row["label"].startswith("'"), repr(row["label"]))
            self.assertEqual(row["change"], "-12.5")
        self.assertEqual(output[-1], {"label": "AAPL", "change": "0"})
        headers = next(csv.reader(io.StringIO(csv_bytes([{"=risky": "AAPL"}]).decode("utf-8"))))
        self.assertEqual(headers, ["'=risky"])

    def test_json_export_preserves_null_and_is_deterministic(self):
        report = {"results": {"sharpe_ratio": None}, "notes": "β"}
        output = report_json(report)
        self.assertEqual(json.loads(output), report)
        self.assertEqual(output, report_json(report))

    def test_reports_exclude_signing_tokens_and_credentials_from_both_export_formats(self):
        freeze = "a" * 64 + "." + "b" * 64
        credential = "example-credential"
        row = {"pnl": -12.5, "freeze_token": freeze, "Api-Key": credential,
               "note": f"Embedded references {freeze} and {credential}.", "auth_hint": "Bearer dummy-token"}
        exported_json = json.loads(report_json(row))
        exported_csv, = csv.DictReader(io.StringIO(csv_bytes([row]).decode("utf-8")))
        self.assertEqual(set(exported_json), {"pnl", "note", "auth_hint"})
        self.assertEqual(set(exported_csv), set(exported_json))
        self.assertEqual(exported_json["pnl"], -12.5)
        self.assertEqual(exported_csv["pnl"], "-12.5")
        for exported in (exported_json, exported_csv):
            text = str(exported)
            for value in (freeze, credential, "dummy-token"):
                self.assertNotIn(value, text)


class FinancialFormattingTests(unittest.TestCase):
    def test_preserves_sign_and_units_without_double_rescaling(self):
        self.assertEqual(percent(-0.0125), "−1.25%")
        self.assertEqual(percent(0.125, digits=1), "12.5%")
        self.assertEqual(number(-1_234.5, digits=1), "−1,234.5")
        self.assertEqual(money(-1_234.5), "−$1,234.50")
        self.assertEqual(money(1_234.5, "CAD"), "C$1,234.50")
        self.assertEqual(money(1_234.5, "CHF"), "CHF 1,234.50")
        self.assertEqual(basis_points(-25.5), "−25.5 bp")

    def test_undefined_values_are_visible_and_distinct_from_zero(self):
        for formatter in (percent, money, number, basis_points):
            for value in (None, float("nan"), float("inf"), True):
                with self.subTest(formatter=formatter.__name__, value=value):
                    self.assertEqual(formatter(value), "—")
                    self.assertNotEqual(formatter(value), formatter(0))
