import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.etf_research import read_holdings_snapshot, run_etf_experiment


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/etf_v1.json"
HOLDINGS = FIXTURE.with_name("etf_v1_holdings.csv")


class ETFResearchTests(unittest.TestCase):
    def test_cli_reproduces_hand_calculated_exposures_and_writes_artifacts(self):
        command = [sys.executable, "-m", "src.etf_research", str(FIXTURE)]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            report_path = directory / "report.json"
            artifacts = directory / "artifacts"
            options = {
                "cwd": ROOT,
                "text": True,
                "env": os.environ | {"MPLCONFIGDIR": temp, "XDG_CACHE_HOME": temp},
            }
            subprocess.check_call(
                command + ["--output", str(report_path), "--artifacts-dir", str(artifacts)], **options,
            )
            output = report_path.read_text()
            self.assertEqual(output, subprocess.check_output(command, **options))
            for filename in (
                "issuer_direct_indirect.png", "issuer_concentration.png", "etf_overlap.png",
                "sector_allocation.png", "concentration_comparison.png", "holdings_coverage.png",
            ):
                self.assertTrue((artifacts / filename).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            for filename, row_count in (
                ("issuers.csv", 4), ("fund_coverage.csv", 2),
                ("fund_overlap.csv", 1), ("fund_overlap_issuers.csv", 2),
                ("scenario_summary.csv", 1),
            ):
                with (artifacts / filename).open(newline="", encoding="utf-8") as file:
                    self.assertEqual(len(list(csv.DictReader(file))), row_count)
            repeated = subprocess.run(command + ["--output", str(report_path)], capture_output=True, **options)
            self.assertNotEqual(repeated.returncode, 0)
            self.assertEqual(report_path.read_text(), output)

        report = json.loads(output)
        self.assertEqual(report["snapshot_sha256"], {
            "config": hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
            "holdings_snapshot": hashlib.sha256(HOLDINGS.read_bytes()).hexdigest(),
        })
        self.assertIn("etf_exposure.py", report["code"]["source_sha256"])
        exposure = report["results"]["exposure"]
        self.assertTrue(exposure["point_in_time"])
        for label, weight in {"identified_equity": 0.79, "non_equity": 0.14, "unresolved": 0.07, "total": 1.0}.items():
            self.assertAlmostEqual(exposure["coverage"][label], weight)
        equity = {row["issuer_id"]: row for row in exposure["issuers"]}
        self.assertAlmostEqual(equity["ISS-A"]["direct"], 0.2)
        self.assertAlmostEqual(equity["ISS-A"]["indirect"], 0.26)
        self.assertAlmostEqual(equity["ISS-A"]["total"], 0.46)
        self.assertAlmostEqual(equity["ISS-A"]["fund_contributions"]["FUND-BROAD"], 0.2)
        self.assertAlmostEqual(equity["ISS-A"]["fund_contributions"]["FUND-TECH"], 0.06)
        self.assertAlmostEqual(exposure["sectors"]["Technology"], 0.65)
        self.assertAlmostEqual(exposure["ticker_concentration"]["largest"], 0.4)
        self.assertAlmostEqual(exposure["issuer_concentration"]["largest"], 0.46)
        self.assertIsNone(exposure["issuer_concentration"]["effective_holdings"])
        overlap, = exposure["fund_overlap"]
        self.assertAlmostEqual(overlap["overlap"], 0.3)
        self.assertNotEqual(overlap["status"], "exact")
        shared = {row["issuer_id"]: row["shared_weight"] for row in overlap["shared_issuers"]}
        self.assertAlmostEqual(shared["ISS-A"], 0.2)
        self.assertAlmostEqual(shared["ISS-C"], 0.1)
        scenario, = report["results"]["scenarios"]
        self.assertAlmostEqual(scenario["known_coverage"], 0.93)
        self.assertAlmostEqual(scenario["unmodeled_weight"], 0.07)
        self.assertAlmostEqual(scenario["pnl_on_identified_exposures"], -11_100)
        self.assertIsNone(scenario["portfolio_pnl"])

    def test_future_publication_is_excluded_and_direct_only_needs_no_snapshot(self):
        report = run_etf_experiment(FIXTURE)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / FIXTURE.name
            config.write_bytes(FIXTURE.read_bytes())
            rows = HOLDINGS.read_text().splitlines(keepends=True)
            (directory / HOLDINGS.name).write_text("".join(row for row in rows if ",2024-02-02," not in row))
            without_future = run_etf_experiment(config)
        self.assertNotEqual(report["snapshot_sha256"]["holdings_snapshot"],
                            without_future["snapshot_sha256"]["holdings_snapshot"])
        original = report["results"]["exposure"]
        earlier = without_future["results"]["exposure"]
        for field in ("issuers", "coverage", "fund_overlap", "sectors"):
            self.assertEqual(original[field], earlier[field])
        self.assertEqual(report["results"]["scenarios"], without_future["results"]["scenarios"])

        direct = run_etf_experiment(FIXTURE.with_name("etf_v1_direct.json"))
        self.assertIsNone(direct["snapshot_sha256"]["holdings_snapshot"])
        exposure = direct["results"]["exposure"]
        self.assertEqual(exposure["coverage"]["identified_equity"], 1)
        self.assertEqual(exposure["fund_overlap"], [])
        self.assertAlmostEqual(exposure["ticker_concentration"]["hhi"], 0.58)
        self.assertEqual(exposure["issuer_concentration"]["hhi"], 1)
        scenario, = direct["results"]["scenarios"]
        self.assertAlmostEqual(scenario["portfolio_pnl"], -1000)
        self.assertAlmostEqual(scenario["ending_value"], 9000)

    def test_holdings_csv_rejects_duplicate_headers_and_nonfinite_weights(self):
        source = HOLDINGS.read_bytes()
        with self.assertRaisesRegex(ValueError, "each field exactly once"):
            read_holdings_snapshot(source.replace(b"publication_date,source,provenance", b"publication_date,source,source"))
        with self.assertRaisesRegex(ValueError, "line 2 needs a finite weight"):
            read_holdings_snapshot(source.replace(b",0.40,", b",NaN,", 1))

    def test_duplicate_security_key_in_config_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / FIXTURE.name
            config.write_text(FIXTURE.read_text().replace('"SEC-A1": 0.2', '"SEC-A1": 0.1, "SEC-A1": 0.2'))
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field: SEC-A1"):
                run_etf_experiment(config)
