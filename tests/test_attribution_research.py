import csv
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.attribution_research import run_attribution_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/attribution_v1.json"


class AttributionResearchTests(unittest.TestCase):
    def test_cli_is_reproducible_and_writes_plot_and_table_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            plots = directory / "plots"
            command = [sys.executable, "-m", "src.attribution_research", str(FIXTURE)]
            options = {"cwd": ROOT, "text": True,
                       "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp}}
            output = subprocess.check_output(command + ["--artifacts-dir", str(plots)], **options)
            self.assertEqual(output, subprocess.check_output(command, **options))
            for filename in ("contributions.png", "correlation_matrix.png",
                             "rolling_risk.png", "concentration_table.png"):
                self.assertTrue((plots / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with (plots / "pairwise_correlations.csv").open(newline="", encoding="utf-8") as file:
                pairs = list(csv.DictReader(file))
            self.assertEqual([(row["left"], row["right"]) for row in pairs
                              if row["highly_correlated"] == "True"], [("AAA", "CCC")])
        report = json.loads(output)
        self.assertEqual(report["snapshot_sha256"],
                         hashlib.sha256(FIXTURE.with_suffix(".csv").read_bytes()).hexdigest())
        self.assertIn("attribution.py", report["code"]["source_sha256"])
        self.assertIn("strategy.py", report["code"]["source_sha256"])
        self.assertEqual(report["experiment"], json.loads(FIXTURE.read_text()))
        results = report["results"]
        self.assertAlmostEqual(results["annualized_portfolio_volatility"], math.sqrt(0.21))
        self.assertAlmostEqual(results["concentration"]["hhi"], 0.375)
        self.assertAlmostEqual(results["concentration"]["effective_holdings"], 8 / 3)
        self.assertEqual([row["ticker"] for row in results["contributions"]], ["AAA", "BBB", "CCC"])
        for row, expected in zip(results["contributions"], (1, -1, 1), strict=True):
            self.assertAlmostEqual(row["percentage_contribution"], expected)
        self.assertEqual(len(results["rolling"]), 3)
        for row in results["rolling"]:
            self.assertAlmostEqual(row["annualized_portfolio_volatility"], math.sqrt(0.315))

    def test_price_cutoff_excludes_even_invalid_future_observations(self):
        original = run_attribution_experiment(FIXTURE)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / FIXTURE.name
            config.write_bytes(FIXTURE.read_bytes())
            prices = original["experiment"]["snapshot"]
            base = FIXTURE.with_suffix(".csv").read_text()
            (directory / prices).write_text(base + "2024-01-09,invalid,0,\n")
            extended = run_attribution_experiment(config)
            self.assertEqual(original["results"], extended["results"])
            self.assertNotEqual(original["snapshot_sha256"], extended["snapshot_sha256"])
            (directory / prices).write_text(base.replace("98.01,99.500625,98.01", "98.01,,98.01"))
            with self.assertRaises(ValueError):
                run_attribution_experiment(config)

    def test_mismatched_tickers_and_price_conventions_fail(self):
        original = json.loads(FIXTURE.read_text())
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / FIXTURE.name
            (directory / original["snapshot"]).write_bytes(FIXTURE.with_suffix(".csv").read_bytes())
            for change, message in (
                ({"weights": {"AAA": 0.5, "BBB": 0.5}}, "Unexpected price data for tickers: CCC"),
                ({"weights": {"AAA": 0.5, "MISSING": 0.5}}, "Missing price data for tickers: MISSING"),
                ({"price_adjustment": "raw"}, "Price adjustment"),
            ):
                with self.subTest(change=change):
                    config.write_text(json.dumps(original | change))
                    with self.assertRaisesRegex(ValueError, message):
                        run_attribution_experiment(config)
