"""Exercise the local Streamlit workflow with its real, in-process FastAPI backend."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
from streamlit.testing.v1 import AppTest

from src.api.app import create_app
from src.dashboard.client import ApiClient
from src.dashboard.visuals import percent


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "dashboard" / "app.py"
PREFIX = "/api/v1"
ANALYSES = {
    "Portfolio overview": "portfolio",
    "Backtesting": "backtest",
    "Strategy reliability": "reliability",
    "Risk attribution": "attribution",
    "Historical stress": "historical",
    "Factor modeling": "factors",
    "Reverse stress": "reverse",
    "ETF exposure": "etf",
}


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.backend = self.enterContext(TestClient(create_app()))
        self.calls = []
        self.override = None
        original = ApiClient.__init__

        def init(client, *args, **kwargs):
            original(client, *args, **(kwargs | {"transport": httpx.MockTransport(self.route)}))

        self.enterContext(patch.object(ApiClient, "__init__", init))

    def route(self, request):
        """Use the real API transport boundary without opening network sockets."""
        entry = {"method": request.method, "path": request.url.path, "response": None}
        self.calls.append(entry)
        if self.override is not None:
            response = self.override(request)
            if response is not None:
                return response
        response = self.backend.request(
            request.method, request.url.raw_path.decode("ascii"),
            content=request.content, headers=request.headers,
        )
        if response.headers.get("content-type") == "application/json":
            entry["response"] = response.json()
        return httpx.Response(response.status_code, content=response.content, headers=response.headers)

    def start(self):
        app = AppTest.from_file(str(APP), default_timeout=20).run()
        self.clean(app)
        return app

    def clean(self, app):
        self.assertFalse(app.exception, [entry.message for entry in app.exception])

    def navigate(self, app, section):
        app.sidebar.radio(key="lab_navigation").set_value(section).run()
        self.clean(app)

    def demo(self, app, slug):
        app.button(key=f"demo:{slug}").click().run()
        self.clean(app)

    def current_report(self, app, slug):
        lab = app.session_state["laboratory"]
        self.assertIn(slug, lab["runs"])
        return lab["runs"][slug]["report"]

    def last_successful_analysis(self):
        candidates = [call["response"] for call in self.calls
                      if call["method"] == "POST" and call["response"] and "results" in call["response"]]
        self.assertTrue(candidates)
        return candidates[-1]

    def test_startup_and_all_nine_research_sections_with_real_api_demos(self):
        app = self.start()
        self.assertEqual(app.sidebar.radio(key="lab_navigation").value, "Portfolio overview")
        self.assertEqual(self.current_report(app, "portfolio"), self.last_successful_analysis())
        for page, slug in ANALYSES.items():
            with self.subTest(page=page):
                self.navigate(app, page)
                call_count = len(self.calls)
                self.demo(app, slug)
                self.assertTrue(any(call["method"] == "POST" for call in self.calls[call_count:]))
                self.assertEqual(self.current_report(app, slug), self.last_successful_analysis())
                report = self.current_report(app, slug)
                self.assertEqual(report["reproducibility"]["data_provenance"]["classification"], "synthetic")
                self.assertTrue(app.get("plotly_chart"), f"No chart was rendered for {page}")
                if slug == "portfolio":
                    daily = report["results"]["daily_returns"]
                    cumulative = report["results"]["cumulative_returns"]
                    self.assertTrue(daily)
                    baseline = min(cumulative)
                    self.assertLess(baseline, min(daily))
                    self.assertEqual(cumulative[baseline], 0)
                    curve = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
                    self.assertEqual(curve["x"], sorted(cumulative))
                    self.assertEqual(curve["y"], [cumulative[date] for date in curve["x"]])
                    metrics = {entry.label: entry.value for entry in app.metric}
                    self.assertEqual(metrics["Total return"], percent(report["results"]["cumulative_return"]))
        self.navigate(app, "Data & methodology")
        self.assertEqual(app.sidebar.radio(key="lab_navigation").value, "Data & methodology")
        self.assertTrue(any(metric.label == "Backend version" for metric in app.metric))
        self.assertTrue(any(call["path"] == f"{PREFIX}/version" for call in self.calls))

    def test_editable_portfolio_uses_analysis_endpoint_and_renders_api_provenance(self):
        app = self.start()
        existing = self.current_report(app, "portfolio")
        controls = next(widget for widget in app.text_area if widget.label == "Portfolio weights (decimal fractions)")
        weights = json.loads(controls.value)
        first, second = list(weights)[:2]
        weights[first] += 0.10
        weights[second] -= 0.10
        call_count = len(self.calls)
        controls.set_value(json.dumps(weights)).run()
        self.clean(app)
        self.assertFalse(any(call["method"] == "POST" for call in self.calls[call_count:]))
        self.assertTrue(any("last completed run" in message.value for message in app.warning))
        self.assertEqual(self.current_report(app, "portfolio"), existing)
        app.button(key="run:portfolio").click().run()
        self.clean(app)
        report = self.current_report(app, "portfolio")
        self.assertEqual(report, self.last_successful_analysis())
        self.assertEqual(report["experiment"]["weights"], weights)
        self.assertNotEqual(report["results"]["cumulative_return"], existing["results"]["cumulative_return"])
        self.assertEqual(report["reproducibility"]["data_provenance"]["classification"], "user_provided")
        self.assertEqual(report["reproducibility"]["data_provenance"]["verification"], "unverified")
        self.assertIn(f"{PREFIX}/portfolio", {call["path"] for call in self.calls if call["method"] == "POST"})
        self.assertTrue(any("unverified provenance" in caption.value for caption in app.caption))

    def test_etf_modes_keep_partial_shock_unavailable_and_support_look_through_only(self):
        app = self.start()
        self.navigate(app, "ETF exposure")
        self.demo(app, "etf")
        report = self.current_report(app, "etf")
        self.assertIsNone(report["results"]["scenarios"][0]["portfolio_pnl"])
        metrics = {entry.label: entry.value for entry in app.metric}
        self.assertEqual(metrics["Full portfolio P&L"], "Unavailable")
        mode = next(widget for widget in app.radio if widget.label == "ETF analysis")
        mode.set_value("Exposure only").run()
        self.demo(app, "etf-exposure")
        exposure_only = self.current_report(app, "etf-exposure")
        self.assertEqual(exposure_only["results"]["exposure"], report["results"]["exposure"])
        self.assertFalse(exposure_only["results"].get("scenarios"))
        self.assertIn(f"{PREFIX}/datasets/etf-exposure/run", {call["path"] for call in self.calls})

    def test_local_price_csv_requires_valid_rows_and_reports_unverified_session_coverage(self):
        app = self.start()
        bundled = self.current_report(app, "portfolio")
        source = next(widget for widget in app.radio if widget.label == "Input source")
        source.set_value("Local uploads").run()
        prices = next(widget for widget in app.file_uploader if widget.label == "Price observations")
        prices.set_value(("invalid.csv", b"Date,ALP,ALP\n2024-02-01,100,110\n", "text/csv")).run()
        before = len(self.calls)
        app.button(key="run:portfolio").click().run()
        self.clean(app)
        self.assertTrue(app.error)
        self.assertFalse(any(call["method"] == "POST" for call in self.calls[before:]))
        self.assertEqual(self.current_report(app, "portfolio"), bundled)

        prices = next(widget for widget in app.file_uploader if widget.label == "Price observations")
        snapshot = ROOT / "tests" / "fixtures" / "dashboard_portfolio_v1.csv"
        prices.set_value((snapshot.name, snapshot.read_bytes(), "text/csv")).run()
        app.button(key="run:portfolio").click().run()
        self.clean(app)
        report = self.current_report(app, "portfolio")
        self.assertEqual(report["results"], bundled["results"])
        self.assertEqual(report["coverage"]["sessions"]["status"], "unverified")
        self.assertEqual(report["reproducibility"]["data_provenance"]["classification"], "user_provided")

    def test_independent_dashboard_sessions_do_not_share_reports(self):
        first = self.start()
        self.navigate(first, "Backtesting")
        self.demo(first, "backtest")
        first_report = self.current_report(first, "backtest")
        second = self.start()
        self.assertNotIn("backtest", second.session_state["laboratory"]["runs"])
        self.assertEqual(first.sidebar.radio(key="lab_navigation").value, "Backtesting")
        self.assertEqual(self.current_report(first, "backtest"), first_report)

    def test_timeout_and_malformed_api_response_show_safe_errors(self):
        app = self.start()
        expected = f"{PREFIX}/datasets/portfolio-lab/run"

        def timeout(request):
            if request.url.path == expected:
                raise httpx.ReadTimeout("private timeout detail", request=request)
            return None

        def malformed(request):
            if request.url.path == expected:
                return httpx.Response(200, content=b"incomplete", headers={"content-type": "application/json"})
            return None

        for override in (timeout, malformed):
            with self.subTest(override=override.__name__):
                self.override = override
                self.demo(app, "portfolio")
                self.assertTrue(app.error)
                messages = [message.value for message in app.error]
                self.assertNotIn("private timeout detail", " ".join(messages))
                self.assertNotIn("Traceback", " ".join(messages))

    def test_startup_without_backend_has_no_fabricated_report_and_can_recover(self):
        def offline(request):
            raise httpx.ConnectError("private connection detail", request=request)

        self.override = offline
        app = self.start()
        self.assertEqual(app.session_state["laboratory"]["runs"], {})
        self.assertTrue(any("Backend unavailable" in caption.value for caption in app.sidebar.caption))
        self.assertNotIn("private connection detail", " ".join(message.value for message in app.error))
        self.override = None
        app.button(key="check-backend").click().run()
        self.clean(app)
        self.assertTrue(any("Backend connected" in caption.value for caption in app.sidebar.caption))
        self.demo(app, "portfolio")
        self.assertEqual(self.current_report(app, "portfolio"), self.last_successful_analysis())

    def test_frozen_holdout_is_scored_by_api_and_development_edit_invalidates_score(self):
        app = self.start()
        self.navigate(app, "Strategy reliability")
        self.demo(app, "reliability")
        development = self.current_report(app, "reliability")
        token = development["results"]["freeze_token"]
        holdout = next(button for button in app.button if button.label == "Score demo holdout")
        holdout.click().run()
        self.clean(app)
        scored = self.last_successful_analysis()["results"]
        self.assertEqual(scored["development_result_sha256"], token.split(".")[0])
        self.assertEqual(scored["selected"], development["results"]["frozen"]["selected"])
        metrics = {entry.label: entry.value for entry in app.metric}
        self.assertEqual(metrics["Holdout strategy return"], percent(scored["strategy"]["net_return"]))
        self.assertEqual(metrics["Holdout benchmark return"], percent(scored["benchmark"]["net_return"]))
        baseline_count = sum(call["path"].endswith("/strategy/walk-forward/holdout") for call in self.calls)
        training = next(widget for widget in app.number_input if widget.label == "Training sessions")
        training.set_value(training.value - 1).run()
        self.clean(app)
        self.assertFalse(any(button.label == "Score demo holdout" and not button.disabled for button in app.button))
        self.assertFalse(any(metric.label == "Holdout strategy return" for metric in app.metric))
        self.assertEqual(
            sum(call["path"].endswith("/strategy/walk-forward/holdout") for call in self.calls),
            baseline_count,
        )

        def malformed_freeze(request):
            if request.url.path == f"{PREFIX}/datasets/reliability-v1/run":
                report = self.backend.post(request.url.path).json()
                report["results"]["freeze_token"] = "invalid"
                return httpx.Response(200, json=report)
            return None

        self.override = malformed_freeze
        self.demo(app, "reliability")
        self.assertTrue(any("invalid holdout freeze" in message.value for message in app.error))
        self.assertFalse(any(button.label == "Score demo holdout" for button in app.button))
