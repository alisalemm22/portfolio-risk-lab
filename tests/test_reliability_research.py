import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.reliability_research import run_development_experiment, run_holdout_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/reliability_v1.json"
HOLDOUT = FIXTURE.with_name("reliability_v1_holdout.csv")


class ReliabilityResearchTests(unittest.TestCase):
    def test_separate_reports_reproduce_and_reject_a_changed_freeze_or_holdout_dates(self):
        report = run_development_experiment(FIXTURE)
        self.assertEqual(report, run_development_experiment(FIXTURE))
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            frozen = directory / "development.json"
            frozen.write_text(json.dumps(report), encoding="utf-8")
            holdout = run_holdout_experiment(FIXTURE, frozen, HOLDOUT)
            self.assertEqual(holdout, run_holdout_experiment(FIXTURE, frozen, HOLDOUT))
            self.assertEqual(holdout["development_report_sha256"],
                             hashlib.sha256(frozen.read_bytes()).hexdigest())
            self.assertEqual(holdout["holdout_snapshot_sha256"],
                             hashlib.sha256(HOLDOUT.read_bytes()).hexdigest())
            self.assertEqual(holdout["selected"], report["frozen"]["selected"])
            self.assertGreater(holdout["selected"]["metrics"]["net_return"], 0)
            self.assertLess(holdout["strategy"]["net_return"], 0)
            self.assertLess(holdout["strategy"]["net_return"], holdout["benchmark"]["net_return"])

            shifted = directory / "shifted.csv"
            shifted.write_text(HOLDOUT.read_text().replace("2024-03-21", "2024-03-22"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "frozen dates"):
                run_holdout_experiment(FIXTURE, frozen, shifted)

            report["frozen"]["selected"]["parameters"]["short_window"] = 1
            frozen.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Saved development report"):
                run_holdout_experiment(FIXTURE, frozen, directory / "unavailable.csv")

    def test_cli_writes_figures_and_candidate_table_without_overwriting_report(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report = directory / "development.json"
            plots = directory / "plots"
            command = [
                sys.executable, "-m", "src.reliability_research", "development", str(FIXTURE),
                "--output", str(report), "--plots-dir", str(plots),
            ]
            options = {
                "cwd": ROOT,
                "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp},
                "capture_output": True,
                "text": True,
            }
            result = subprocess.run(command, **options)
            self.assertEqual(result.returncode, 0, result.stderr)
            first = report.read_bytes()
            for filename in ("training_sensitivity.png", "fold_comparison.png"):
                self.assertTrue((plots / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with (plots / "training_candidates.csv").open(newline="", encoding="utf-8") as file:
                candidates = list(csv.DictReader(file))
            self.assertEqual(len(candidates), json.loads(first)["diagnostics"]["total_candidate_attempts"])
            self.assertNotIn("evaluation_start", candidates[0])

            repeated = subprocess.run(command, **options)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(report.read_bytes(), first)
