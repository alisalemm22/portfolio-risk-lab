import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.reverse_stress_research import run_reverse_stress_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/reverse_stress_v1.json"
SINGLE_FACTOR = FIXTURE.with_name("reverse_stress_v1_single_factor.json")


class ReverseStressResearchTests(unittest.TestCase):
    def test_cli_reproduces_constrained_frontier_and_writes_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            artifacts = directory / "artifacts"
            output = directory / "report.json"
            command = [sys.executable, "-m", "src.reverse_stress_research", str(FIXTURE)]
            options = {
                "cwd": ROOT,
                "text": True,
                "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp},
            }
            subprocess.check_call(command + ["--output", str(output), "--artifacts-dir", str(artifacts)],
                                  **options)
            first = output.read_text()
            self.assertEqual(first, subprocess.check_output(command, **options))
            for name in ("vulnerability_frontier.png", "optimized_factor_shocks.png",
                         "pnl_contributions.png", "model_sensitivity.png"):
                chart = artifacts / name
                self.assertTrue(chart.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), chart.name)
            for name in ("target_vs_achieved.csv", "optimized_factor_shocks.csv", "asset_pnl.csv",
                         "factor_pnl.csv", "model_sensitivity.csv"):
                table = artifacts / name
                with table.open(newline="", encoding="utf-8") as file:
                    rows = list(csv.DictReader(file))
                self.assertTrue(rows, name)
                if name == "target_vs_achieved.csv":
                    self.assertEqual({row["method"] for row in rows}, {"constrained", "unconstrained_reference"})

        report = json.loads(first)
        self.assertEqual({item["status"] for item in report["session_coverage"].values()}, {"validated"})
        self.assertIn("scipy", report["dependencies"])
        self.assertIn("reverse_stress.py", report["code"]["source_sha256"])
        variants = report["results"]["variants"]
        self.assertEqual([variant["kind"] for variant in variants],
                         ["primary", "independent_covariance", "estimation_window", "estimation_window", "bounds"])
        five, ten, twenty, thirty = variants[0]["outcomes"]
        self.assertEqual([outcome["status"] for outcome in (five, ten, twenty, thirty)],
                         ["success", "success", "success", "infeasible"])
        self.assertEqual(ten["target_loss_amount"], 10_000)
        self.assertAlmostEqual(thirty["maximum_loss_fraction"], 0.2144)
        self.assertIsNone(thirty["solution"])
        self.assertEqual(variants[-1]["outcomes"][-1]["status"], "success")

        # The base fixture has diagonal covariance and its 5% target never touches a bound.
        variance = (8 / 7) * ((0.88 * 0.01) ** 2 + (0.2 * 0.02) ** 2 + (0.00008 * 10) ** 2)
        self.assertAlmostEqual(five["solution"]["magnitude"], 0.05 / math.sqrt(variance), places=6)
        self.assertAlmostEqual(five["solution"]["magnitude"], five["unconstrained"]["magnitude"], places=6)

        # The 20% target pins the market and rates at their adverse limits.
        shocks = twenty["solution"]["factor_shocks"]
        self.assertAlmostEqual(shocks["MKT"]["value"], -0.08, places=7)
        self.assertAlmostEqual(shocks["RATE"]["value"], 50, places=6)
        self.assertAlmostEqual(shocks["TECH"]["value"], -0.628, places=7)
        self.assertTrue(twenty["binding_constraints"])
        forward = twenty["solution"]["forward"]
        self.assertAlmostEqual(forward["pnl"], -20_000, places=4)
        self.assertAlmostEqual(sum(forward["asset_pnl"].values()), forward["pnl"])
        self.assertAlmostEqual(sum(forward["factor_pnl"].values()), forward["pnl"])

    def test_single_factor_fixture_has_exact_solution_and_rejects_impossible_asset_loss(self):
        report = run_reverse_stress_experiment(SINGLE_FACTOR)
        ten, sixty = report["results"]["variants"][0]["outcomes"]
        self.assertEqual(ten["status"], "success")
        solution = ten["solution"]
        self.assertAlmostEqual(solution["factor_shocks"]["MKT"]["value"], -0.1)
        self.assertAlmostEqual(solution["magnitude"], math.sqrt(30))
        self.assertAlmostEqual(solution["forward"]["asset_pnl"]["AAA"], -1500)
        self.assertAlmostEqual(solution["forward"]["asset_pnl"]["BBB"], 500)
        self.assertEqual(sixty["status"], "infeasible")
        self.assertAlmostEqual(sixty["maximum_loss_fraction"], 0.5)
        self.assertIsNone(sixty["solution"])
        reference = sixty["unconstrained"]["forward"]
        self.assertAlmostEqual(reference["asset_return_impacts"]["AAA"], -1.2)
        self.assertIn({"type": "asset_loss_beyond_100_percent", "ticker": "AAA"}, reference["domain_flags"])

    def test_offsetting_betas_make_positive_loss_infeasible(self):
        config = json.loads(SINGLE_FACTOR.read_text())
        for key in ("asset_snapshot", "factor_snapshot", "session_calendar"):
            config[key] = str(SINGLE_FACTOR.with_name(config[key]))
        config["weights"] = {"AAA": 0.5, "BBB": 0.5}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "zero_exposure.json"
            path.write_text(json.dumps(config))
            report = run_reverse_stress_experiment(path)
        self.assertAlmostEqual(report["results"]["model"]["portfolio_betas"]["MKT"], 0)
        for outcome in report["results"]["variants"][0]["outcomes"]:
            self.assertEqual(outcome["status"], "infeasible")
            self.assertAlmostEqual(outcome["maximum_loss_fraction"], 0)
            self.assertIsNone(outcome["solution"])
