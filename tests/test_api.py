from copy import deepcopy
from pathlib import Path
import unittest

from fastapi.testclient import TestClient
import pandas as pd

from src.api.app import create_app
from src.attribution_research import run_attribution_experiment
from src.etf_research import run_etf_experiment
from src.factor_research import run_factor_experiment
from src.reliability import run_holdout
from src.reliability_research import run_development_experiment
from src.research import read_snapshot, run_experiment
from src.reverse_stress_research import run_reverse_stress_experiment
from src.strategy_research import run_strategy_experiment
from src.stress_research import run_stress_experiment


PREFIX = "/api/v1"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PATHS = {
    "/health", "/version", "/datasets", "/datasets/{dataset_id}", "/datasets/{dataset_id}/run",
    "/portfolio", "/strategy/backtest", "/strategy/walk-forward/development",
    "/strategy/walk-forward/holdout", "/risk/attribution", "/stress/historical",
    "/stress/factors", "/stress/reverse", "/etf/exposure", "/etf/shocks",
}
ENVELOPE_FIELDS = {
    "results", "assumptions", "coverage", "warnings", "experiment", "reproducibility",
    "application_version",
}


class ApiIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = cls.enterClassContext(TestClient(create_app()))

    def dataset(self, identifier):
        response = self.client.get(f"{PREFIX}/datasets/{identifier}")
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()
        self.assertEqual(document["id"], identifier)
        return document

    def report(self, endpoint, body=None):
        response = self.client.post(endpoint, json=body) if body is not None else self.client.post(endpoint)
        self.assertEqual(response.status_code, 200, response.text)
        document = response.json()
        self.assertTrue(ENVELOPE_FIELDS <= document.keys())
        self.assertIsInstance(document["warnings"], list)
        return document

    def assert_controlled_error(self, response):
        self.assertEqual(response.status_code, 422, response.text)
        self.assertTrue({"code", "message", "details"} <= response.json()["error"].keys())

    def test_health_version_and_openapi_document_every_contract(self):
        for resource in ("health", "version"):
            with self.subTest(resource=resource):
                response = self.client.get(f"{PREFIX}/{resource}")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIsInstance(response.json(), dict)
                self.assertTrue(response.json())
        schema = self.client.get("/openapi.json")
        self.assertEqual(schema.status_code, 200, schema.text)
        paths = schema.json()["paths"]
        self.assertTrue({PREFIX + path for path in PATHS} <= paths.keys())
        self.assertEqual(self.client.get("/openapi.json").json(), schema.json())
        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("/openapi.json", docs.text)

    def test_each_bundled_demo_has_a_replayable_request_and_valid_endpoint(self):
        response = self.client.get(f"{PREFIX}/datasets")
        self.assertEqual(response.status_code, 200, response.text)
        catalog = response.json()
        entries = catalog["datasets"] if isinstance(catalog, dict) else catalog
        seen = set()
        expected = {PREFIX + path for path in PATHS if not path.startswith(("/health", "/version", "/datasets"))
                    and path != "/strategy/walk-forward/holdout"}
        for entry in entries:
            identifier = entry["id"]
            with self.subTest(identifier=identifier):
                demo = self.dataset(identifier)
                endpoint = demo["endpoint"]
                seen.add(endpoint)
                self.assertTrue(endpoint.startswith(f"{PREFIX}/"))
                bundled = self.report(f"{PREFIX}/datasets/{identifier}/run")
                provided = self.report(endpoint, demo["request"])
                self.assertEqual(bundled["results"], provided["results"])
                self.assertNotEqual(bundled["reproducibility"], provided["reproducibility"])
        self.assertEqual(seen, expected)

    def test_portfolio_returns_match_direct_cli_research_and_are_deterministic(self):
        demo = self.dataset("portfolio")
        report = self.report(demo["endpoint"], demo["request"])
        repeated = self.report(demo["endpoint"], demo["request"])
        direct = run_experiment(FIXTURES / "portfolio_v1.json")
        for key, value in direct["results"].items():
            self.assertEqual(report["results"][key], value, key)
        self.assertEqual(report, repeated)
        self.assertAlmostEqual(report["results"]["cumulative_return"], -0.0025)
        self.assertAlmostEqual(report["results"]["max_drawdown"], -0.05)

    def test_portfolio_window_preserves_results_with_unavailable_future_prices(self):
        demo = self.dataset("portfolio")
        supplied = deepcopy(demo["request"])
        expected = self.report(demo["endpoint"], supplied)
        supplied["prices"]["dates"].append("2024-01-05")
        for values in supplied["prices"]["columns"].values():
            values.append(None)
        observed = self.report(demo["endpoint"], supplied)
        self.assertEqual(observed["results"], expected["results"])
        self.assertEqual(observed["coverage"], expected["coverage"])
        self.assertNotEqual(observed["reproducibility"]["snapshot_sha256"],
                            expected["reproducibility"]["snapshot_sha256"])

    def test_strategy_results_reuse_execution_engine_and_preserve_undefined_sharpe(self):
        demo = self.dataset("strategy-v1")
        result = self.report(demo["endpoint"], demo["request"])["results"]
        direct = run_strategy_experiment(FIXTURES / "strategy_v1.json")
        for key in ("evaluation", "signals", "strategy", "benchmark"):
            self.assertEqual(result[key], direct[key], key)
        cash_only = deepcopy(demo["request"])
        observations = len(cash_only["prices"]["dates"])
        descending = [100 - i for i in range(observations)]
        cash_only["prices"]["columns"] = {"Open": descending, "Close": descending}
        strategy = self.report(demo["endpoint"], cash_only)["results"]["strategy"]
        self.assertEqual(strategy["metrics"]["net_return"], 0)
        self.assertIsNone(strategy["metrics"]["sharpe_ratio"])

    def test_attribution_and_historical_stress_match_direct_research(self):
        attribution = self.dataset("attribution")
        risk = self.report(attribution["endpoint"], attribution["request"])["results"]
        self.assertEqual(risk, run_attribution_experiment(FIXTURES / "attribution_v1.json")["results"])
        stress = self.dataset("historical-stress")
        scenarios = self.report(stress["endpoint"], stress["request"])["results"]["scenarios"]
        direct = run_stress_experiment(FIXTURES / "stress_v1.json")["results"]
        for api_scenario, cli_scenario in zip(scenarios, direct, strict=True):
            self.assertEqual(api_scenario["session_coverage"]["status"], "validated")
            self.assertEqual(cli_scenario["session_coverage"]["status"], "unverified")
            self.assertEqual(
                {k: v for k, v in api_scenario.items() if k != "session_coverage"},
                {k: v for k, v in cli_scenario.items() if k != "session_coverage"},
            )

    def test_factor_estimation_forward_pnl_and_reverse_stress_match_direct_research(self):
        factor = self.dataset("factor-shocks")
        api_factor = self.report(factor["endpoint"], factor["request"])["results"]
        direct_factor = run_factor_experiment(FIXTURES / "factor_v1.json")["results"]
        self.assertEqual(api_factor, direct_factor)
        self.assertAlmostEqual(api_factor["scenarios"][-1]["pnl"], -9_640)

        reverse = self.dataset("reverse-stress")
        api_reverse = self.report(reverse["endpoint"], reverse["request"])["results"]
        direct_reverse = run_reverse_stress_experiment(FIXTURES / "reverse_stress_v1.json")["results"]
        self.assertEqual(api_reverse, direct_reverse)
        solved, *_, rejected = api_reverse["variants"][0]["outcomes"]
        self.assertEqual(solved["status"], "success")
        self.assertAlmostEqual(solved["solution"]["forward"]["pnl"], -5_000)
        self.assertEqual(rejected["status"], "infeasible")
        self.assertIsNone(rejected["solution"])
        self.assertAlmostEqual(rejected["maximum_loss_fraction"], 0.2144)

    def test_etf_lookup_preserves_incomplete_coverage_and_partial_shock_pnl(self):
        lookthrough = self.dataset("etf-exposure")
        shock = self.dataset("etf-shocks")
        exposure = self.report(lookthrough["endpoint"], lookthrough["request"])["results"]["exposure"]
        shocked = self.report(shock["endpoint"], shock["request"])["results"]
        direct = run_etf_experiment(FIXTURES / "etf_v1.json")["results"]
        self.assertEqual(exposure, direct["exposure"])
        self.assertEqual(shocked, direct)
        self.assertAlmostEqual(exposure["coverage"]["unresolved"], 0.07)
        self.assertEqual(exposure["fund_overlap"][0]["status"], "observed_lower_bound")
        scenario, = shocked["scenarios"]
        self.assertAlmostEqual(scenario["pnl_on_identified_exposures"], -11_100)
        self.assertIsNone(scenario["portfolio_pnl"])

    def test_etf_signed_holding_reaches_engine_and_stays_unresolved(self):
        demo = self.dataset("etf-exposure")
        payload = deepcopy(demo["request"])
        eligible = [row for row in payload["holdings"]
                    if row["fund_id"] == "FUND-BROAD" and row["publication_date"] <= payload["as_of"]]
        eligible[0]["weight"] = 1.2
        eligible[1]["weight"] = -0.2
        result = self.report(demo["endpoint"], payload)["results"]["exposure"]
        self.assertTrue(any(row["reason"] == "signed_or_short_fund" for row in result["unresolved"]))

    def frozen_holdout(self):
        demo = self.dataset("reliability-v1")
        development = demo["request"]
        report = self.report(demo["endpoint"], development)["results"]
        held = read_snapshot((FIXTURES / "reliability_v1_holdout.csv").read_bytes()).astype(float)
        holdout_prices = {
            "dates": [day.date().isoformat() for day in held.index],
            "columns": held.astype(object).where(held.notna(), None).to_dict(orient="list"),
        }
        return report, {"development": development, "freeze_token": report["freeze_token"],
                        "holdout_prices": holdout_prices}, held

    def test_holdout_results_match_direct_engine_and_cannot_change_selected_parameters(self):
        development, payload, held = self.frozen_holdout()
        direct = run_development_experiment(FIXTURES / "reliability_v1.json")
        for key in ("grid", "folds", "diagnostics"):
            self.assertEqual(development[key], direct[key], key)
        self.assertEqual(development["frozen"]["selected"], direct["frozen"]["selected"])
        prices = payload["development"]["prices"]
        bars = pd.DataFrame(prices["columns"], index=pd.to_datetime(prices["dates"]), dtype=float)
        configuration = payload["development"]
        execution = {key: configuration[key] for key in ("fee_bps", "slippage_bps", "cost_scenarios")}
        expected = run_holdout(bars, held, development["frozen"], **execution)
        endpoint = f"{PREFIX}/strategy/walk-forward/holdout"
        original = self.report(endpoint, payload)["results"]
        for key, value in expected.items():
            self.assertEqual(original[key], value, key)
        self.assertEqual(original["selected"], development["frozen"]["selected"])
        self.assertEqual(original["development_result_sha256"], payload["freeze_token"].split(".")[0])
        alternate = deepcopy(payload)
        alternate["holdout_prices"]["columns"]["Close"][-1] *= 1.2
        changed = self.report(endpoint, alternate)["results"]
        self.assertEqual(changed["selected"], original["selected"])
        self.assertEqual(changed["development_result_sha256"], original["development_result_sha256"])
        self.assertNotEqual(changed["benchmark"]["net_return"], original["benchmark"]["net_return"])

    def test_holdout_rejects_tampered_token_development_and_pinned_dates(self):
        _, payload, _ = self.frozen_holdout()
        endpoint = f"{PREFIX}/strategy/walk-forward/holdout"
        altered_signature = deepcopy(payload)
        token = payload["freeze_token"]
        altered_signature["freeze_token"] = ("1" if token[0] == "0" else "0") + token[1:]
        altered_development = deepcopy(payload)
        altered_development["development"]["prices"]["columns"]["Close"][0] *= 1.2
        alternate_dates = deepcopy(payload)
        alternate_dates["holdout_prices"]["dates"][-1] = "2024-03-22"
        for label, body in (("token", altered_signature), ("training", altered_development),
                            ("dates", alternate_dates)):
            with self.subTest(label=label):
                response = self.client.post(endpoint, json=body)
                self.assert_controlled_error(response)

    def test_walk_forward_budget_rejects_oversized_search_before_evaluation(self):
        demo = self.dataset("reliability-v1")
        request = demo["request"] | {"train_sessions": 2, "evaluation_sessions": 2}
        response = self.client.post(demo["endpoint"], json=request)
        self.assert_controlled_error(response)
