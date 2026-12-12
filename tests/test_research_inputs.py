from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.attribution_research import run_attribution_experiment
from src.reliability_research import run_development_experiment, run_holdout_experiment
from src.research import run_experiment
from src.research_inputs import decode_json
from src.strategy_research import run_strategy_experiment
from src.stress_research import run_stress_experiment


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
