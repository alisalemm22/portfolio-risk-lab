"""Verify backend resource and logging boundaries with real child processes."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from src.api.app import APP_VERSION, create_app
from src.api.operational import AnalysisExecutor, LOGGER
from src.api.settings import ApiSettings


PREFIX = "/api/v1"
PORTFOLIO = f"{PREFIX}/portfolio"
DEMO = f"{PREFIX}/datasets/portfolio/run"
PRIVATE = "PRIVATE_SYNTHETIC_OPERATION_MARKER"

# The test process uses the production subprocess transport. Only the workload
# is replaced so every branch can be tested without relying on solver timing.
WORKER = """
import json
import os
from pathlib import Path
import signal
import sys
import time

workdir = Path(sys.argv[1])
request = json.load(sys.stdin)
mode = (workdir / "mode").read_text()
if mode == "spin":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
(workdir / "pid").write_text(str(os.getpid()))
if mode == "spin":
    while True:
        pass
if mode == "hold":
    while not (workdir / "release").exists():
        time.sleep(0.01)
if mode == "crash":
    print("Worker diagnostic: " + request["body"]["provenance"]["source"], file=sys.stderr, flush=True)
    os._exit(73)
if mode == "malformed":
    sys.stdout.write("200\\n{" + request["body"]["provenance"]["source"])
elif mode == "ambiguous":
    sys.stdout.write('200\\n{"results":{},"results":{}}')
elif mode == "nonfinite":
    sys.stdout.write('200\\n{"results":{"value":NaN}}')
else:
    sys.stdout.write("200\\n" + json.dumps({
        "results": {}, "assumptions": {}, "coverage": {}, "warnings": [],
        "experiment": {}, "reproducibility": {}, "application_version": "synthetic-test",
    }))
"""


class ApiOperationalTests(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.set_mode("success")

    def set_mode(self, mode):
        (self.workdir / "mode").write_text(mode, encoding="utf-8")

    def application(self, **options):
        settings = ApiSettings(**({"analysis_concurrency": 1, "analysis_rate_per_minute": 120} | options))
        runner = AnalysisExecutor(settings, command=(sys.executable, "-c", WORKER, str(self.workdir)))
        return create_app(settings, executor=runner)

    def client(self, **options):
        return self.enterContext(TestClient(self.application(**options), raise_server_exceptions=False))

    def request_data(self, client):
        response = client.get(f"{PREFIX}/datasets/portfolio")
        response.raise_for_status()
        return response.json()["request"] | {"provenance": {"kind": "synthetic", "source": PRIVATE}}

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["error"]["code"], code)
        self.assertNotIn(PRIVATE, response.text)
        self.assertNotIn("Traceback", response.text)
        self.assertTrue(response.headers.get("X-Request-ID"))

    def started_pid(self):
        marker = self.workdir / "pid"
        text = marker.read_text(encoding="utf-8") if marker.exists() else ""
        return int(text) if text else None

    def wait_for_worker(self):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            if pid := self.started_pid():
                return pid
            time.sleep(0.01)
        self.fail("The synthetic worker did not start.")

    @unittest.skipUnless(os.name == "posix", "Requires POSIX process existence checks")
    def test_hard_deadline_kills_and_reaps_cpu_worker_and_releases_slot(self):
        client = self.client(analysis_timeout_seconds=1)
        self.set_mode("spin")
        started = time.monotonic()
        with self.assertLogs(LOGGER, level="INFO") as logs:
            response = client.post(DEMO)
        elapsed = time.monotonic() - started
        self.assert_error(response, 504, "analysis_timeout")
        self.assertLess(elapsed, 4)
        self.assertIn("analysis_timeout", " ".join(logs.output))

        pid = self.started_pid()
        self.assertIsNotNone(pid, "The CPU-bound worker did not execute before the deadline.")
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.set_mode("success")
        self.assertEqual(client.post(DEMO).status_code, 200)

    def test_shared_concurrency_rejects_direct_analysis_but_health_stays_responsive(self):
        client = self.client(analysis_timeout_seconds=8)
        payload = self.request_data(client)
        self.set_mode("hold")
        with ThreadPoolExecutor(max_workers=1) as caller:
            active = caller.submit(client.post, DEMO)
            try:
                self.wait_for_worker()
                self.assertFalse(active.done())
                with self.assertLogs(LOGGER, level="INFO") as logs:
                    rejected = client.post(PORTFOLIO, json=payload)
                self.assert_error(rejected, 503, "analysis_overloaded")
                self.assertIn("analysis_overloaded", " ".join(logs.output))
                live = client.get(f"{PREFIX}/health")
                ready = client.get(f"{PREFIX}/ready")
                self.assertEqual(live.status_code, 200)
                self.assertEqual(ready.status_code, 200)
                self.assertEqual(live.json()["application_version"], APP_VERSION)
                self.assertEqual(ready.json()["application_version"], APP_VERSION)
            finally:
                (self.workdir / "release").touch()
            self.assertEqual(active.result(timeout=5).status_code, 200)
        self.assertEqual(client.post(PORTFOLIO, json=payload).status_code, 200)

    def test_rate_limit_uses_transport_peer_and_applies_across_analysis_routes(self):
        async def exercise():
            app = self.application(analysis_rate_per_minute=1)
            marker = self.workdir / "pid"
            first = httpx.ASGITransport(app=app, client=("192.0.2.20", 12345))
            second = httpx.ASGITransport(app=app, client=("192.0.2.21", 12345))
            options = {"base_url": "http://testserver"}
            async with (
                httpx.AsyncClient(transport=first, **options) as client,
                httpx.AsyncClient(transport=second, **options) as independent,
            ):
                payload = (await client.get(f"{PREFIX}/datasets/portfolio")).json()["request"]
                self.assertEqual((await client.post(PORTFOLIO, json=payload)).status_code, 200)
                marker.unlink()
                rejected = await client.post(DEMO, headers={
                    "Forwarded": "for=198.51.100.101",
                    "X-Forwarded-For": "198.51.100.101",
                    "X-Real-IP": "198.51.100.101",
                })
                self.assert_error(rejected, 429, "analysis_rate_limited")
                self.assertGreater(int(rejected.headers["Retry-After"]), 0)
                self.assertFalse(marker.exists(), "Rejected request started a worker.")
                self.assertEqual((await client.get(f"{PREFIX}/health")).status_code, 200)
                self.assertEqual((await independent.post(DEMO)).status_code, 200)

        asyncio.run(exercise())

    def test_rate_limit_has_bounded_global_capacity(self):
        async def exercise():
            app = self.application(analysis_rate_per_minute=1)
            for index in range(1, 6):
                transport = httpx.ASGITransport(app=app, client=(f"192.0.2.{index}", 12345))
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                    response = await client.post(DEMO)
                if index <= 4:
                    self.assertEqual(response.status_code, 200)
                else:
                    self.assert_error(response, 429, "analysis_rate_limited")

        asyncio.run(exercise())

    def test_worker_crash_is_controlled_without_logging_stderr_and_releases_slot(self):
        client = self.client()
        payload = self.request_data(client)
        self.set_mode("crash")
        with self.assertLogs(LOGGER, level="INFO") as logs:
            response = client.post(PORTFOLIO, json=payload)
        self.assert_error(response, 503, "analysis_worker_failed")
        self.assertIn("analysis_worker_failed", " ".join(logs.output))
        self.assertNotIn(PRIVATE, " ".join(logs.output))
        self.set_mode("success")
        self.assertEqual(client.post(DEMO).status_code, 200)

    def test_worker_result_rejects_duplicate_fields_and_nonfinite_numbers(self):
        client = self.client()
        for mode in ("ambiguous", "nonfinite"):
            with self.subTest(mode=mode):
                self.set_mode(mode)
                self.assert_error(client.post(DEMO), 503, "analysis_worker_failed")
        self.set_mode("success")
        self.assertEqual(client.post(DEMO).status_code, 200)

    @unittest.skipUnless(os.name == "posix", "Requires POSIX process existence checks")
    def test_task_cancellation_reaps_worker_and_releases_admission(self):
        async def exercise():
            self.set_mode("hold")
            transport = httpx.ASGITransport(app=self.application(analysis_timeout_seconds=8))
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                request = asyncio.create_task(client.post(DEMO))
                try:
                    async with asyncio.timeout(4):
                        while (pid := self.started_pid()) is None:
                            await asyncio.sleep(0.01)
                finally:
                    request.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(request, timeout=3)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                self.set_mode("success")
                self.assertEqual((await client.post(DEMO)).status_code, 200)

        asyncio.run(exercise())

    @unittest.skipUnless(os.name == "posix", "Requires POSIX process existence checks")
    def test_client_disconnect_reaps_worker_without_waiting_for_deadline(self):
        async def exercise():
            app = self.application(analysis_timeout_seconds=8)
            self.set_mode("hold")
            scope = {
                "type": "http", "method": "POST", "http_version": "1.1", "scheme": "http",
                "path": DEMO, "query_string": b"", "headers": [],
                "client": ("192.0.2.10", 12345), "server": ("testserver", 80),
            }
            disconnected = asyncio.Event()
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await disconnected.wait()
                return {"type": "http.disconnect"}

            async def send(_message):
                pass

            with self.assertLogs(LOGGER, level="INFO") as logs:
                in_flight = asyncio.create_task(app(scope, receive, send))
                try:
                    async with asyncio.timeout(4):
                        while (pid := self.started_pid()) is None:
                            await asyncio.sleep(0.01)
                finally:
                    disconnected.set()
                    await asyncio.wait_for(in_flight, timeout=3)
            self.assertIn("client_disconnected", " ".join(logs.output))
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            self.set_mode("success")
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://testserver") as client:
                self.assertEqual((await client.post(DEMO)).status_code, 200)

        asyncio.run(exercise())

    def test_malformed_worker_response_is_sanitized(self):
        client = self.client()
        self.set_mode("malformed")
        response = client.post(PORTFOLIO, json=self.request_data(client))
        self.assert_error(response, 503, "analysis_worker_failed")

    def test_oversized_request_cannot_start_analysis(self):
        client = self.client(max_body_bytes=512)
        oversized = json.dumps({"observations": "1" * 1000})
        response = client.post(PORTFOLIO, content=oversized, headers={"Content-Type": "application/json"})
        self.assert_error(response, 413, "request_too_large")
        self.assertIsNone(self.started_pid())

    def test_slow_upload_releases_admission_without_starting_worker(self):
        async def exercise():
            async def delayed_body():
                yield b"{"
                await asyncio.sleep(3)
                yield b"}"

            transport = httpx.ASGITransport(app=self.application())
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                with patch("src.api.errors.MAX_REQUEST_BODY_TIMEOUT_SECONDS", 0.05):
                    response = await client.post(
                        PORTFOLIO, content=delayed_body(), headers={"Content-Type": "application/json"},
                    )
                self.assert_error(response, 408, "request_timeout")
                self.assertIsNone(self.started_pid())
                self.assertEqual((await client.post(DEMO)).status_code, 200)

        asyncio.run(exercise())

    def test_logs_use_generated_ids_and_safe_endpoint_names_without_user_data(self):
        client = self.client()
        data = self.request_data(client)
        with self.assertLogs(LOGGER, level="INFO") as logs:
            accepted = client.post(PORTFOLIO, json=data, headers={
                "X-Request-ID": PRIVATE, "Authorization": f"Bearer {PRIVATE}",
            })
            missing = client.get(f"{PREFIX}/datasets/{PRIVATE}?key={PRIVATE}")
        self.assertEqual(accepted.status_code, 200)
        self.assert_error(missing, 404, "not_found")
        accepted_id = accepted.headers["X-Request-ID"]
        missing_id = missing.headers["X-Request-ID"]
        self.assertNotEqual(accepted_id, missing_id)
        self.assertNotEqual(accepted_id, PRIVATE)
        records = " ".join(logs.output)
        for value in (f"request_id={accepted_id}", f"request_id={missing_id}", f"version={APP_VERSION}",
                      "endpoint=portfolio", "status=200", "status=404", "duration_ms="):
            self.assertIn(value, records)
        self.assertNotIn(PRIVATE, records)
