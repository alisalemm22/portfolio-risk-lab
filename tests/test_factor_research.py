import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from src.factor_research import run_factor_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/factor_v1.json"


def _copy_experiment(directory):
    config = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for key in ("asset_snapshot", "factor_snapshot", "session_calendar"):
        shutil.copyfile(FIXTURE.with_name(config[key]), directory / config[key])
    path = directory / FIXTURE.name
    path.write_text(json.dumps(config), encoding="utf-8")
    return path, config


class FactorResearchTests(unittest.TestCase):
    def test_cli_reproduces_hand_calculated_joint_shock_and_writes_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            artifacts = directory / "artifacts"
            command = [sys.executable, "-m", "src.factor_research", str(FIXTURE)]
            options = {"cwd": ROOT, "text": True,
                       "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp}}
            first = subprocess.check_output(command + ["--artifacts-dir", str(artifacts)], **options)
            self.assertEqual(first, subprocess.check_output(command, **options))
            self.assertTrue((artifacts / "factor_correlation.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            for filename, count in (
                ("asset_factor_sensitivity.csv", 2), ("portfolio_factor_exposures.csv", 3),
                ("factor_diagnostics.csv", 3), ("regression_diagnostics.csv", 2),
                ("scenario_factor_pnl.csv", 9), ("scenario_asset_pnl.csv", 6),
                ("estimation_window_sensitivity.csv", 6), ("estimation_window_scenario_pnl.csv", 6),
            ):
                with (artifacts / filename).open(newline="", encoding="utf-8") as file:
                    self.assertEqual(len(list(csv.DictReader(file))), count)
        report = json.loads(first)
        self.assertEqual(set(report["snapshot_sha256"]), {"asset_snapshot", "factor_snapshot", "calendar_sessions"})
        self.assertEqual({coverage["status"] for coverage in report["session_coverage"].values()}, {"validated"})
        self.assertIn("factors.py", report["code"]["source_sha256"])
        result = report["results"]
        betas = result["model"]["portfolio_betas"]
        for name, expected in {"MKT": 0.88, "TECH": 0.2, "RATE": -0.00008}.items():
            self.assertAlmostEqual(betas[name], expected)
        zero, market, joint = result["scenarios"]
        self.assertEqual(zero["pnl"], 0)
        self.assertAlmostEqual(market["pnl"], -8800)
        self.assertAlmostEqual(joint["portfolio_return_impact"], -0.0964)
        self.assertAlmostEqual(joint["pnl"], -9640)
        self.assertAlmostEqual(joint["ending_value"], 90360)
        self.assertAlmostEqual(joint["asset_pnl"]["AAA"], -9660)
        self.assertAlmostEqual(joint["asset_pnl"]["BBB"], 20)
        for name, expected in {"MKT": -7040, "TECH": -2400, "RATE": -200}.items():
            self.assertAlmostEqual(joint["factor_pnl"][name], expected)
        self.assertFalse(any(item["unstable"] for item in result["sensitivity"]["portfolio_beta_stability"].values()))

    def test_calendar_detects_jointly_missing_session_and_is_optional(self):
        original = run_factor_experiment(FIXTURE)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path, config = _copy_experiment(directory)
            config |= {"estimation_window": 7, "sensitivity_windows": []}
            path.write_text(json.dumps(config))
            for key in ("asset_snapshot", "factor_snapshot"):
                snapshot = directory / config[key]
                content = snapshot.read_text().splitlines()
                snapshot.write_text("".join(f"{line}\n" for line in content if not line.startswith("2024-01-16")))
            with self.assertRaisesRegex(ValueError, "Missing sessions: 2024-01-16"):
                run_factor_experiment(path)
            del config["session_calendar"]
            path.write_text(json.dumps(config))
            report = run_factor_experiment(path)
            self.assertNotIn("calendar_sessions", report["snapshot_sha256"])
            self.assertEqual({item["status"] for item in report["session_coverage"].values()}, {"unverified"})
        self.assertEqual(original["results"]["model"]["estimation"]["observations"], 8)

    def test_future_values_excluded_and_regime_change_flags_unstable_beta(self):
        original = run_factor_experiment(FIXTURE)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path, config = _copy_experiment(directory)
            assets = directory / config["asset_snapshot"]
            assets.write_text(assets.read_text() + "2024-01-19,INVALID,INVALID\n")
            report = run_factor_experiment(path)
            self.assertEqual(original["results"], report["results"])
            self.assertNotEqual(original["snapshot_sha256"]["asset_snapshot"], report["snapshot_sha256"]["asset_snapshot"])
            assets.write_text(assets.read_text().replace("2024-01-08,-0.0005,-0.0190", "2024-01-08,-0.0005,0.32"))
            stress = run_factor_experiment(path)["results"]["sensitivity"]
            self.assertTrue(stress["portfolio_beta_stability"]["MKT"]["sign_reversal"])
            self.assertTrue(stress["asset_beta_stability"]["AAA"]["MKT"]["unstable"])

    def test_rank_deficient_fixture_and_duplicate_config_fail(self):
        with self.assertRaisesRegex(ValueError, "Rank-deficient"):
            run_factor_experiment(FIXTURE.with_name("factor_v1_rank_deficient.json"))
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "duplicate.json"
            config.write_text(FIXTURE.read_text().replace('"AAA": 0.6', '"AAA": 0.01, "AAA": 0.6'))
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field: AAA"):
                run_factor_experiment(config)
