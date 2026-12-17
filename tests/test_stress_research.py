import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.stress_research import run_stress_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/stress_v1.json"


class StressResearchTests(unittest.TestCase):
    def test_cli_reproduces_hand_calculated_accounts_and_writes_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            artifacts = directory / "artifacts"
            report_path = directory / "report.json"
            command = [sys.executable, "-m", "src.stress_research", str(FIXTURE)]
            options = {"cwd": ROOT, "text": True,
                       "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp}}
            subprocess.check_call(command + ["--output", str(report_path), "--artifacts-dir", str(artifacts)],
                                  **options)
            output = report_path.read_text()
            self.assertEqual(output, subprocess.check_output(command, **options))
            for filename in ("scenario_01.png", "scenario_02.png"):
                self.assertTrue((artifacts / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            for filename, expected_rows in (
                ("scenario_summary.csv", 8), ("scenario_equity.csv", 24), ("scenario_asset_pnl.csv", 12),
            ):
                with (artifacts / filename).open(newline="", encoding="utf-8") as file:
                    self.assertEqual(len(list(csv.DictReader(file))), expected_rows)
            repeated = subprocess.run(command + ["--output", str(report_path)], capture_output=True, **options)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(report_path.read_text(), output)

        report = json.loads(output)
        self.assertEqual(report["snapshot_sha256"],
                         hashlib.sha256(FIXTURE.with_suffix(".csv").read_bytes()).hexdigest())
        self.assertIn("stress.py", report["code"]["source_sha256"])
        recovered, partial = report["results"]
        hold, rebalanced = recovered["runs"]
        baseline = hold["portfolio"]["daily"][0]
        self.assertEqual(baseline, {
            "date": "2024-01-02", "equity": 10_000, "daily_return": None, "drawdown": 0,
        })
        self.assertAlmostEqual(hold["portfolio"]["ending_value"], 10_000)
        self.assertAlmostEqual(rebalanced["portfolio"]["ending_value"], 10_000 * 0.92 * (1 + 0.6 * 0.25 - 0.4 / 11))
        for run in recovered["runs"]:
            self.assertEqual(run["portfolio"]["recovery_status"], "recovered")
            self.assertEqual(run["portfolio"]["recovery_date"], "2024-01-04")
            self.assertEqual(run["portfolio"]["peak_to_recovery_sessions"], 2)
            self.assertAlmostEqual(run["portfolio"]["max_drawdown"], -0.08)

        hold, rebalanced = partial["runs"]
        for run in partial["runs"]:
            self.assertEqual(run["portfolio"]["recovery_status"], "unrecovered")
            self.assertIsNone(run["portfolio"]["recovery_date"])
            self.assertAlmostEqual(run["benchmark"]["ending_value"], 7500)
            self.assertAlmostEqual(run["portfolio"]["max_drawdown"], -0.38)
        self.assertAlmostEqual(hold["portfolio"]["ending_value"], 6400)
        self.assertAlmostEqual(rebalanced["portfolio"]["ending_value"], 6634)
        self.assertAlmostEqual(rebalanced["portfolio"]["asset_pnl"]["AAA"], -2256)
        self.assertAlmostEqual(rebalanced["portfolio"]["asset_pnl"]["BBB"], -1110)

    def test_missing_prices_fail_only_if_in_requested_window(self):
        config = json.loads(FIXTURE.read_text())
        source = FIXTURE.with_suffix(".csv").read_text()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "test.json"
            snapshot = directory / config["snapshot"]
            snapshot.write_text(source.replace("2024-01-09,100,100,100", "2024-01-09,,invalid,"))
            path.write_text(json.dumps(config))
            self.assertEqual(run_stress_experiment(path)["results"], run_stress_experiment(FIXTURE)["results"])
            snapshot.write_text(source.replace("2024-01-08,70,75,60", "2024-01-08,70,75,"))
            output = directory / "report.json"
            command = [sys.executable, "-m", "src.stress_research", str(path), "--output", str(output)]
            failed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("Partial rebound", failed.stderr)
            self.assertIn("Missing price observations in scenario for tickers: AAA", failed.stderr)
            self.assertFalse(output.exists())

    def test_duplicate_json_fields_are_rejected_before_loading_data(self):
        config = FIXTURE.read_text().replace('"AAA": 0.6', '"AAA": 0.01, "AAA": 0.6')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.json"
            path.write_text(config)
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field: AAA"):
                run_stress_experiment(path)
