import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.strategy_research import run_strategy_experiment


FIXTURE = Path(__file__).parent / "fixtures" / "strategy_v1.json"


class StrategyResearchTests(unittest.TestCase):
    def test_offline_cli_is_deterministic_and_matches_hand_ledger(self):
        command = [sys.executable, "-m", "src.strategy_research", str(FIXTURE.resolve())]
        root = FIXTURE.resolve().parents[2]
        first = subprocess.check_output(command, cwd=root, text=True)
        second = subprocess.check_output(command, cwd=root, text=True)
        self.assertEqual(first, second)
        report = json.loads(first)
        self.assertEqual(report["snapshot_sha256"],
                         hashlib.sha256(FIXTURE.with_suffix(".csv").read_bytes()).hexdigest())
        self.assertEqual(report["experiment"], json.loads(FIXTURE.read_text()))
        self.assertEqual(report["evaluation"], {
            "first_session": "2024-01-05", "last_session": "2024-01-09", "observations": 3,
        })
        self.assertIn("backtest.py", report["code"]["source_sha256"])
        self.assertIn("strategy.py", report["code"]["source_sha256"])
        self.assertEqual(set(report["dependencies"]), {"python", "numpy", "pandas", "yfinance"})

        strategy, benchmark = report["strategy"], report["benchmark"]
        self.assertAlmostEqual(strategy["daily"][-1]["cash"], 784.08)
        self.assertAlmostEqual(benchmark["daily"][-1]["equity"], 1_400)
        self.assertAlmostEqual(strategy["metrics"]["gross_return"], 80 / 120 - 1)
        self.assertAlmostEqual(strategy["metrics"]["net_return"], 784.08 / 1224.12 - 1)
        self.assertAlmostEqual(strategy["metrics"]["total_trading_costs"], 40.04)
        self.assertAlmostEqual(benchmark["metrics"]["gross_return"], 140 / 120 - 1)
        self.assertAlmostEqual(benchmark["metrics"]["total_trading_costs"], 24.12)
        self.assertEqual([trade["execution_date"] for trade in strategy["trades"]],
                         ["2024-01-05", "2024-01-08"])
        self.assertEqual(report["signals"][-1]["target"], 1)
        self.assertIsNone(report["signals"][0]["target"])

    def test_blank_open_is_unavailable_and_defaults_are_recorded(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            config_path = folder / "experiment.json"
            config = json.loads(FIXTURE.read_text())
            for key in ("fee_bps", "slippage_bps", "starting_capital", "start", "end"):
                del config[key]
            config_path.write_text(json.dumps(config))
            snapshot = FIXTURE.with_suffix(".csv").read_text().replace("2024-01-05,120", "2024-01-05,")
            (folder / config["snapshot"]).write_text(snapshot)
            report = run_strategy_experiment(config_path)
        self.assertEqual(report["experiment"]["starting_capital"], 10_000)
        self.assertEqual(report["experiment"]["fee_bps"], 0)
        self.assertEqual(report["strategy"]["trades"], [])
        self.assertEqual(report["benchmark"]["trades"][0]["execution_date"], "2024-01-08")

    def test_unlabeled_or_incompatible_inputs_fail_clearly(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / "experiment.json"
            config = json.loads(FIXTURE.read_text())
            for change, message in (
                ({"price_basis": "adjusted_close_only"}, "Price basis"),
                ({"currency": "usd"}, "Currency"),
                ({"start": 20240105}, "Evaluation dates"),
                ({"fee": 1}, "Unknown strategy"),
            ):
                with self.subTest(change=change):
                    path.write_text(json.dumps(config | change))
                    with self.assertRaisesRegex(ValueError, message):
                        run_strategy_experiment(path)
            path.write_text(json.dumps(config))
            (folder / config["snapshot"]).write_text("Date,Close\n2024-01-02,100\n")
            with self.assertRaisesRegex(ValueError, "Date, Open, and Close"):
                run_strategy_experiment(path)
