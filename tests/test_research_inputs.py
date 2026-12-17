import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from src.attribution_research import run_attribution_experiment
from src.reliability_research import run_development_experiment, run_holdout_experiment
from src.research import run_experiment
from src.research_inputs import decode_json, read_session_calendar, validate_session_coverage
from src.strategy_research import run_strategy_experiment
from src.stress_research import run_stress_experiment


FIXTURES = Path(__file__).parent / "fixtures"


class StrictJsonTests(unittest.TestCase):
    def test_rejects_duplicate_fields_in_nested_objects(self):
        with self.assertRaisesRegex(ValueError, "Duplicate JSON field: AAA"):
            decode_json('{"weights": {"AAA": 0.9, "AAA": 0.5}}')

    def test_rejects_non_finite_numbers(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Non-finite JSON number"):
                decode_json(f'{{"numbers": [{value}]}}')
        self.assertEqual(decode_json(b'{"numbers": [1e3, null]}'), {"numbers": [1000.0, None]})

    def test_all_research_runners_reject_duplicate_fields_before_loading_snapshots(self):
        runners = (run_experiment, run_strategy_experiment, run_development_experiment,
                   run_attribution_experiment, run_stress_experiment)
        with TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            config.write_text('{"snapshot": "first.csv", "snapshot": "second.csv"}')
            for runner in runners:
                with self.subTest(runner=runner.__name__), self.assertRaisesRegex(
                    ValueError, "Duplicate JSON field: snapshot",
                ):
                    runner(config)

    def test_saved_development_report_rejects_duplicate_fields(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            frozen = path / "frozen.json"
            frozen.write_text('{"frozen": {"holdout_sessions": 1, "holdout_sessions": 2}}')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field: holdout_sessions"):
                run_holdout_experiment(path / "config.json", frozen, path / "holdout.csv")


class SessionCoverageTests(unittest.TestCase):
    def test_calendar_requires_real_unique_sorted_dates_and_exact_header(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calendar.csv"
            for malformed in (
                "", "Date\n", "date\n2024-01-02\n", "Date\n2024-1-02\n",
                "Date\n2024-02-30\n", "Date\n2024-01-02,extra\n",
                "Date\n2024-01-02\n2024-01-02\n", "Date\n2024-01-03\n2024-01-02\n",
            ):
                with self.subTest(contents=malformed), self.assertRaises(ValueError):
                    path.write_text(malformed)
                    read_session_calendar(path)
            path.write_text("Date\n2024-01-02\n2024-01-04\n")
            self.assertEqual([day.date().isoformat() for day in read_session_calendar(path)],
                             ["2024-01-02", "2024-01-04"])

    def test_exact_inclusive_scope_and_provenance(self):
        observed = pd.DatetimeIndex(["2024-01-05", "2024-01-08"])
        expected = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"])
        report = validate_session_coverage(observed, expected, start="2024-01-05", end="2024-01-08")
        self.assertEqual(report, {
            "status": "validated", "start": "2024-01-05", "end": "2024-01-08",
            "observed_sessions": 2, "expected_sessions": 2,
            "expected_sessions_sha256": hashlib.sha256(b"2024-01-05\n2024-01-08\n").hexdigest(),
        })
        unchecked = validate_session_coverage(observed, None)
        self.assertEqual(unchecked["status"], "unverified")
        self.assertIsNone(unchecked["expected_sessions"])
        self.assertIsNone(unchecked["expected_sessions_sha256"])

    def test_missing_and_unexpected_rows_and_calendar_bounds(self):
        observed = pd.DatetimeIndex(["2024-01-04", "2024-01-06", "2024-01-08"])
        expected = pd.DatetimeIndex(["2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"])
        with self.assertRaisesRegex(ValueError, "Missing sessions: 2024-01-05.*Unexpected sessions: 2024-01-06"):
            validate_session_coverage(observed, expected)
        with self.assertRaisesRegex(ValueError, "calendar does not cover"):
            validate_session_coverage(expected, expected, end="2024-01-10")
        with self.assertRaisesRegex(ValueError, "Missing sessions: 2024-01-08"):
            validate_session_coverage(expected[:2], expected, end="2024-01-08")

    def _prepare_fixture(self, folder, name, *, additional_snapshots=()):
        fixture = FIXTURES / (name + ".json")
        config = json.loads(fixture.read_text())
        dates = []
        for filename in (config["snapshot"], *additional_snapshots):
            source = (FIXTURES / filename).read_text()
            (folder / filename).write_text(source)
            dates.extend(row.split(",", 1)[0] for row in source.splitlines()[1:])
        calendar = folder / "sessions.csv"
        calendar.write_text("Date\n" + "".join(f"{day}\n" for day in dates))
        path = folder / "config.json"
        path.write_text(json.dumps(config | {"session_calendar": calendar.name}))
        return path, folder / config["snapshot"]

    def test_analytics_and_strategy_runners_validate_calendar_or_report_unverified(self):
        for name, runner, missing in (
            ("portfolio_v1", run_experiment, "2024-01-03"),
            ("attribution_v1", run_attribution_experiment, "2024-01-08"),
            ("strategy_v1", run_strategy_experiment, "2024-01-08"),
        ):
            with self.subTest(runner=runner.__name__), TemporaryDirectory() as folder:
                path, snapshot = self._prepare_fixture(Path(folder), name)
                self.assertEqual(runner(path)["session_coverage"]["status"], "validated")
                self.assertEqual(runner(FIXTURES / (name + ".json"))["session_coverage"]["status"], "unverified")
                snapshot.write_text("".join(row for row in snapshot.read_text().splitlines(keepends=True)
                                            if not row.startswith(missing)))
                with self.assertRaisesRegex(ValueError, f"Missing sessions: {missing}"):
                    runner(path)

    def test_historical_replay_checks_each_scenario_and_its_predecessor(self):
        with TemporaryDirectory() as folder:
            path, snapshot = self._prepare_fixture(Path(folder), "stress_v1")
            results = run_stress_experiment(path)["results"]
            self.assertEqual(results[0]["session_coverage"]["start"], "2024-01-02")
            self.assertEqual(results[1]["session_coverage"]["start"], "2024-01-04")
            config = json.loads(path.read_text())
            config["scenarios"] = [config["scenarios"][1]]
            path.write_text(json.dumps(config))
            snapshot.write_text("".join(row for row in snapshot.read_text().splitlines(keepends=True)
                                        if not row.startswith("2024-01-04")))
            with self.assertRaisesRegex(ValueError, "Partial rebound.*Missing sessions: 2024-01-04"):
                run_stress_experiment(path)

    def test_reliability_freezes_expected_dates_and_checks_holdout_separately(self):
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            holdout = "reliability_v1_holdout.csv"
            config, _ = self._prepare_fixture(folder, "reliability_v1", additional_snapshots=(holdout,))
            report = run_development_experiment(config)
            self.assertEqual(report["session_coverage"]["status"], "validated")
            self.assertEqual(report["frozen"]["planned_session_dates"][0], "2024-03-12")
            frozen = folder / "frozen.json"
            frozen.write_text(json.dumps(report))
            actual = folder / holdout
            result = run_holdout_experiment(config, frozen, actual)
            self.assertEqual(result["session_coverage"]["start"], "2024-03-11")
            self.assertEqual(result["session_coverage"]["status"], "validated")
            actual.write_text("".join(row for row in actual.read_text().splitlines(keepends=True)
                                      if not row.startswith("2024-03-13")))
            with self.assertRaisesRegex(ValueError, "Missing sessions: 2024-03-13"):
                run_holdout_experiment(config, frozen, actual)
