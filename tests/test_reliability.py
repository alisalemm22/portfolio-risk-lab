import copy
import json
import unittest
from unittest.mock import patch

import pandas as pd

from src.backtest import run_backtest
from src.reliability import parameter_grid, run_development, run_holdout, select_candidate


REGIME_CHANGE = [110, 100, 120, 80, 120, 110, 120, 120, 90, 110, 90, 120, 80,
                 100, 100, 120, 100]
SETTINGS = {
    "short_windows": [1, 2],
    "long_windows": [3, 5],
    "train_sessions": 5,
    "evaluation_sessions": 3,
    "holdout_sessions": 4,
}


def make_bars(closes):
    return pd.DataFrame(
        {"Open": closes, "Close": closes}, dtype=float,
        index=pd.bdate_range("2024-01-02", periods=len(closes)),
    )


def candidate(short, long, net, sharpe):
    return {
        "parameters": {"short_window": short, "long_window": long},
        "metrics": {"net_return": net, "sharpe_ratio": sharpe},
    }


class SelectionTests(unittest.TestCase):
    def test_grid_is_sorted_and_keeps_only_valid_pairs(self):
        self.assertEqual(parameter_grid([4, 1], [5, 3]), [(1, 3), (1, 5), (4, 5)])

    def test_grid_rejects_invalid_axes_and_empty_grid(self):
        for short, long in (([], [3]), ([1], []), ([1, 1], [3]), ([1], [3, 3]),
                            ([2.5], [3]), ([True], [3]), ([0], [3]), ([4], [3])):
            with self.subTest(short=short, long=long), self.assertRaises(ValueError):
                parameter_grid(short, long)

    def test_selection_uses_requested_metric_and_breaks_ties_deterministically(self):
        preferred = candidate(1, 3, 0.20, 1.0)
        highest_sharpe = candidate(2, 5, 0.19, 3.0)
        scores = [
            candidate(2, 3, 0.20, 1.0), candidate(1, 5, 0.20, None),
            preferred, highest_sharpe,
        ]
        self.assertEqual(select_candidate(scores, "net_return"), preferred)
        self.assertEqual(select_candidate(scores[::-1], "net_return"), preferred)
        self.assertEqual(select_candidate(scores, "sharpe_ratio"), highest_sharpe)
        self.assertEqual(select_candidate(scores[:-1], "sharpe_ratio"), preferred)

    def test_all_undefined_sharpe_has_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "defined training sharpe_ratio"):
            run_development(make_bars([100] * 13), objective="sharpe_ratio", **SETTINGS)


class WalkForwardTests(unittest.TestCase):
    def setUp(self):
        bars = make_bars(REGIME_CHANGE)
        self.development = bars.iloc[:13]
        self.holdout = bars.iloc[13:]

    def test_training_has_full_warmup_and_candidate_scoring_stops_before_evaluation(self):
        with patch("src.reliability.run_backtest", wraps=run_backtest) as backtest:
            result = run_development(self.development, **SETTINGS)

        fold = result["folds"][0]
        self.assertEqual(fold["training"], {"start": "2024-01-09", "end": "2024-01-15", "sessions": 5})
        self.assertEqual(fold["evaluation"], {"start": "2024-01-16", "end": "2024-01-18", "sessions": 3})
        self.assertEqual([entry["parameters"] for entry in fold["candidates"]], result["grid"])
        fit_calls = backtest.call_args_list[:4]
        for call in fit_calls:
            pd.testing.assert_frame_equal(call.args[0], self.development.iloc[:10])
            self.assertEqual(call.kwargs["start"], self.development.index[5])
        self.assertEqual(result["diagnostics"]["total_candidate_attempts"], 8)
        self.assertEqual(result["frozen"]["warmup_sessions"], 5)

    def test_rolling_and_expanding_windows_have_disjoint_evaluations(self):
        bars = make_bars((REGIME_CHANGE * 2)[:25])
        rolling = run_development(bars, mode="rolling", **SETTINGS)
        expanding = run_development(bars, mode="expanding", **SETTINGS)

        self.assertEqual(len(rolling["folds"]), 5)
        for i, (roll, expand) in enumerate(zip(rolling["folds"], expanding["folds"])):
            self.assertEqual(roll["evaluation"], expand["evaluation"])
            self.assertEqual(roll["training"]["sessions"], 5)
            self.assertEqual(expand["training"]["sessions"], 5 + 3 * i)
            self.assertEqual(expand["training"]["start"], bars.index[5].date().isoformat())
            self.assertLess(roll["training"]["end"], roll["evaluation"]["start"])
            if i:
                self.assertLess(rolling["folds"][i - 1]["evaluation"]["end"], roll["evaluation"]["start"])

    def test_partial_trailing_block_is_only_included_in_final_refit(self):
        bars = make_bars((REGIME_CHANGE * 2)[:24])
        report = run_development(bars, **SETTINGS)
        self.assertEqual(len(report["folds"]), 4)
        self.assertEqual(report["folds"][-1]["evaluation"]["end"], bars.index[-3].date().isoformat())
        self.assertEqual(report["frozen"]["training"]["end"], bars.index[-1].date().isoformat())
        self.assertTrue(all(fold["evaluation"]["sessions"] == 3 for fold in report["folds"]))

    def test_future_sessions_can_change_scoring_without_changing_prior_selection(self):
        original = run_development(self.development, **SETTINGS)
        modified = self.development.copy()
        modified.iloc[-1] = 200
        revised = run_development(modified, **SETTINGS)
        original_fold, revised_fold = original["folds"][0], revised["folds"][0]
        self.assertEqual(original_fold["selected"], revised_fold["selected"])
        self.assertEqual(original_fold["candidates"], revised_fold["candidates"])
        self.assertNotEqual(original_fold["strategy"]["net_return"], revised_fold["strategy"]["net_return"])

        bars = make_bars((REGIME_CHANGE * 2)[:25])
        original_full = run_development(bars, **SETTINGS)
        bars.iloc[13:, bars.columns.get_loc("Close")] = 150
        revised_full = run_development(bars, **SETTINGS)
        self.assertEqual(original_full["folds"][0], revised_full["folds"][0])

    def test_synthetic_training_winner_fails_to_generalize(self):
        development = run_development(self.development, **SETTINGS)
        fold = development["folds"][0]
        # Training takes an eventual 90 -> 110 trade. Evaluation instead buys
        # at 120 and exits at 80. Buy-and-hold starts at 90 and marks at 80.
        self.assertEqual(fold["selected"]["parameters"], {"short_window": 2, "long_window": 3})
        self.assertAlmostEqual(fold["selected"]["metrics"]["net_return"], 110 / 90 - 1)
        self.assertAlmostEqual(fold["strategy"]["net_return"], 80 / 120 - 1)
        self.assertAlmostEqual(fold["benchmark"]["net_return"], 80 / 90 - 1)
        self.assertAlmostEqual(fold["deterioration"]["evaluation_minus_training_net_return"], -5 / 9)
        self.assertLess(fold["deterioration"]["evaluation_minus_training_excess_growth_per_session"], 0)
        self.assertEqual(development["diagnostics"]["folds_outperforming_benchmark"], 0)

    def test_cost_sensitivity_reuses_selection_and_keeps_the_comparable_benchmark(self):
        scenario = {"fee_bps": 100, "slippage_bps": 100}
        base = run_development(self.development, **SETTINGS)["folds"][0]
        stressed = run_development(self.development, cost_scenarios=[scenario], **SETTINGS)["folds"][0]
        self.assertEqual(base["selected"], stressed["selected"])
        self.assertEqual(base["evaluation"], stressed["evaluation"])
        alternate = stressed["cost_sensitivity"][0]
        self.assertEqual({key: alternate[key] for key in scenario}, scenario)
        for label in ("strategy", "benchmark"):
            self.assertLess(alternate[label]["net_return"], base[label]["net_return"])
            self.assertAlmostEqual(alternate[label]["gross_return"], base[label]["gross_return"])
            self.assertEqual(alternate[label]["trade_count"], base[label]["trade_count"])
        self.assertAlmostEqual(alternate["strategy"]["net_return"],
                               (80 * 0.99 * 0.99) / (120 * 1.01 * 1.01) - 1)
        self.assertAlmostEqual(alternate["benchmark"]["net_return"], 80 / (90 * 1.01 * 1.01) - 1)

    def test_invalid_and_duplicate_cost_scenarios_are_rejected(self):
        cost = {"fee_bps": 100, "slippage_bps": 100}
        cases = [
            ([{"fee_bps": 100}], "requires"),
            ([cost, cost.copy()], "unique"),
            ([cost | {"fee_bps": True}], "basis points"),
            ([cost | {"fee_bps": -1}], "basis points"),
            ([cost | {"slippage_bps": 10_000}], "basis points"),
            ([cost | {"slippage_bps": float("inf")}], "basis points"),
        ]
        for scenarios, message in cases:
            with self.subTest(scenarios=scenarios), self.assertRaisesRegex(ValueError, message):
                run_development(self.development, cost_scenarios=scenarios, **SETTINGS)

    def test_holdout_scores_frozen_parameters_without_reselection(self):
        first = run_development(self.development, **SETTINGS)
        frozen = copy.deepcopy(first["frozen"])
        modified = self.holdout.copy()
        modified.iloc[-1] = 150
        with patch("src.reliability.select_candidate", side_effect=AssertionError("Holdout refit")):
            holdout = run_holdout(self.development, self.holdout, first["frozen"])
            revised = run_holdout(self.development, modified, first["frozen"])
        self.assertEqual(first["frozen"], frozen)
        self.assertEqual(holdout["selected"], frozen["selected"])
        self.assertEqual(holdout["selected"], revised["selected"])
        self.assertLess(frozen["training"]["end"], holdout["evaluation"]["start"])
        self.assertEqual(holdout["evaluation"]["sessions"], 4)
        self.assertEqual(holdout["selected"]["parameters"], {"short_window": 1, "long_window": 3})
        self.assertAlmostEqual(holdout["strategy"]["net_return"], 100 / 120 - 1)
        self.assertAlmostEqual(revised["strategy"]["net_return"], 150 / 120 - 1)
        self.assertAlmostEqual(holdout["benchmark"]["net_return"], 0)

    def test_report_is_reproducible_and_validation_rejects_incomplete_periods(self):
        first = run_development(self.development, **SETTINGS)
        second = run_development(self.development, **SETTINGS)
        self.assertEqual(json.dumps(first, sort_keys=True, allow_nan=False),
                         json.dumps(second, sort_keys=True, allow_nan=False))
        with self.assertRaisesRegex(ValueError, "Insufficient development history"):
            run_development(self.development.iloc[:-1], **SETTINGS)
        with self.assertRaisesRegex(ValueError, "frozen number of sessions"):
            run_holdout(self.development, self.holdout.iloc[:-1], first["frozen"])
        with self.assertRaisesRegex(ValueError, "strictly later"):
            run_holdout(self.development, self.development.iloc[-4:], first["frozen"])
