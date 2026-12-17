import json
import math
import unittest

import numpy as np
import pandas as pd

from src.attribution import analyze_risk


def daily_returns(columns):
    return pd.DataFrame(
        columns,
        index=pd.bdate_range("2024-01-02", periods=len(next(iter(columns.values())))),
    )


class AttributionTests(unittest.TestCase):
    def setUp(self):
        self.returns = daily_returns({"AAA": [-0.10, 0, 0.10], "BBB": [0.05, 0, -0.05]})
        self.weights = {"AAA": 0.5, "BBB": 0.5}

    def analyze(self, returns=None, weights=None, **settings):
        values = self.returns if returns is None else returns
        defaults = {"as_of": "2024-01-04", "estimation_window": 3, "rolling_window": 2}
        return analyze_risk(
            values, self.weights if weights is None else weights, **(defaults | settings),
        )

    def test_sample_covariance_and_signed_euler_contributions_match_by_hand(self):
        result = self.analyze()
        covariance = result["covariance"]
        self.assertAlmostEqual(covariance["AAA"]["AAA"], 0.01)
        self.assertAlmostEqual(covariance["BBB"]["BBB"], 0.0025)
        self.assertAlmostEqual(covariance["AAA"]["BBB"], -0.005)
        self.assertAlmostEqual(covariance["BBB"]["AAA"], -0.005)
        scale = math.sqrt(252)
        # Portfolio returns [-2.5%, 0, +2.5%] have a sample standard deviation of 2.5%.
        self.assertAlmostEqual(result["annualized_portfolio_volatility"], 0.025 * scale)
        by_ticker = {entry["ticker"]: entry for entry in result["contributions"]}
        for ticker, marginal, component, fraction in (
            ("AAA", 0.10, 0.05, 2), ("BBB", -0.05, -0.025, -1),
        ):
            with self.subTest(ticker=ticker):
                self.assertEqual(by_ticker[ticker]["weight"], 0.5)
                self.assertAlmostEqual(by_ticker[ticker]["marginal_volatility"], marginal * scale)
                self.assertAlmostEqual(by_ticker[ticker]["component_volatility"], component * scale)
                self.assertAlmostEqual(by_ticker[ticker]["percentage_contribution"], fraction)
        self.assertAlmostEqual(
            sum(entry["component_volatility"] for entry in by_ticker.values()),
            result["annualized_portfolio_volatility"],
        )
        self.assertAlmostEqual(sum(entry["percentage_contribution"] for entry in by_ticker.values()), 1)

    def test_largest_top_three_hhi_and_effective_holdings(self):
        returns = daily_returns({
            "AAA": [-0.10, 0, 0.10], "BBB": [0.03, 0, -0.03],
            "CCC": [0.02, 0, -0.02], "DDD": [0.01, 0, -0.01],
        })
        weights = {"AAA": 0.4, "BBB": 0.3, "CCC": 0.2, "DDD": 0.1}
        concentration = self.analyze(returns, weights)["concentration"]
        self.assertAlmostEqual(concentration["largest_weight"], 0.4)
        self.assertAlmostEqual(concentration["top_three_weight"], 0.9)
        self.assertAlmostEqual(concentration["hhi"], 0.30)
        self.assertAlmostEqual(concentration["effective_holdings"], 10 / 3)

    def test_reordering_ticker_columns_and_weights_does_not_change_any_output(self):
        original = self.analyze()
        reordered = self.analyze(self.returns[["BBB", "AAA"]], {"BBB": 0.5, "AAA": 0.5})
        self.assertEqual(original, reordered)
        self.assertEqual(
            json.dumps(original, allow_nan=False, sort_keys=True),
            json.dumps(reordered, allow_nan=False, sort_keys=True),
        )

    def test_negative_correlation_is_reported_but_does_not_trigger_positive_threshold(self):
        result = self.analyze()
        self.assertAlmostEqual(result["correlation"]["AAA"]["BBB"], -1)
        self.assertEqual(len(result["pairwise_correlations"]), 1)
        pair, = result["pairwise_correlations"]
        self.assertEqual((pair["left"], pair["right"]), ("AAA", "BBB"))
        self.assertAlmostEqual(pair["correlation"], -1)
        self.assertEqual(result["highly_correlated_pairs"], [])

    def test_high_positive_correlation_is_flagged_but_undefined_is_never_flagged(self):
        values = daily_returns({
            "AAA": [-0.10, 0, 0.10], "BBB": [-0.05, 0, 0.05], "CCC": [0.01] * 3,
        })
        result = self.analyze(values, {"AAA": 0.4, "BBB": 0.4, "CCC": 0.2})
        self.assertAlmostEqual(result["correlation"]["AAA"]["BBB"], 1)
        self.assertIsNone(result["correlation"]["CCC"]["CCC"])
        self.assertIsNone(result["correlation"]["AAA"]["CCC"])
        self.assertAlmostEqual(result["covariance"]["AAA"]["CCC"], 0)
        pair, = result["highly_correlated_pairs"]
        self.assertEqual((pair["left"], pair["right"]), ("AAA", "BBB"))
        self.assertAlmostEqual(pair["correlation"], 1)
        self.assertEqual(len(result["pairwise_correlations"]), 3)
        json.dumps(result, allow_nan=False)

    def test_correlation_threshold_changes_the_flags_without_changing_the_estimate(self):
        values = daily_returns({"AAA": [-0.10, 0, 0.10], "BBB": [-0.10, 0.10, 0]})
        lower = self.analyze(values, correlation_threshold=0.4)
        higher = self.analyze(values, correlation_threshold=0.6)
        self.assertEqual(lower["correlation"], higher["correlation"])
        self.assertAlmostEqual(lower["correlation"]["AAA"]["BBB"], 0.5)
        self.assertEqual(len(lower["highly_correlated_pairs"]), 1)
        self.assertEqual(higher["highly_correlated_pairs"], [])

    def test_perfect_hedge_has_no_defined_volatility_attribution(self):
        result = self.analyze(weights={"AAA": 1 / 3, "BBB": 2 / 3})
        self.assertEqual(result["annualized_portfolio_volatility"], 0)
        self.assertAlmostEqual(result["covariance"]["AAA"]["BBB"], -0.005)
        for entry in result["contributions"]:
            self.assertIsNone(entry["marginal_volatility"])
            self.assertIsNone(entry["component_volatility"])
            self.assertIsNone(entry["percentage_contribution"])
        json.dumps(result, allow_nan=False)

    def test_single_asset_reconciles_and_has_no_correlation_pairs(self):
        result = self.analyze(self.returns[["AAA"]], {"AAA": 1})
        entry, = result["contributions"]
        self.assertAlmostEqual(entry["component_volatility"], 0.1 * math.sqrt(252))
        self.assertAlmostEqual(entry["percentage_contribution"], 1)
        self.assertEqual(result["concentration"]["effective_holdings"], 1)
        self.assertEqual(result["pairwise_correlations"], [])


class RollingAndValidationTests(unittest.TestCase):
    def setUp(self):
        self.returns = daily_returns({
            "AAA": [0.01, -0.01, 0.02, 0.01],
            "BBB": [0.02, -0.02, 0.01, 0.02],
        })
        self.weights = {"AAA": 0.5, "BBB": 0.5}

    def analyze(self, returns=None, weights=None, **settings):
        defaults = {"as_of": "2024-01-05", "estimation_window": 4, "rolling_window": 2}
        return analyze_risk(
            self.returns if returns is None else returns,
            self.weights if weights is None else weights,
            **(defaults | settings),
        )

    def test_rolling_windows_are_trailing_and_use_only_their_rows(self):
        result = self.analyze()
        self.assertEqual(result["estimation"], {"start": "2024-01-02", "end": "2024-01-05", "observations": 4})
        windows = result["rolling"]
        self.assertEqual([(row["start"], row["end"]) for row in windows], [
            ("2024-01-02", "2024-01-03"), ("2024-01-03", "2024-01-04"),
            ("2024-01-04", "2024-01-05"),
        ])
        expected_volatility = [0.03 * math.sqrt(126), 0.03 * math.sqrt(126), 0.0]
        for window, correlation, volatility in zip(windows, [1, 1, -1], expected_volatility):
            self.assertAlmostEqual(window["pairwise_correlations"][0]["correlation"], correlation)
            self.assertAlmostEqual(window["annualized_portfolio_volatility"], volatility)

    def test_as_of_boundary_excludes_later_values_and_uses_recent_estimation_rows(self):
        expected = self.analyze(estimation_window=3)
        future = pd.DataFrame(
            {"AAA": [np.nan, -1.5], "BBB": [np.inf, 7]},
            index=pd.to_datetime(["2024-01-08", "2024-01-09"]),
        )
        actual = self.analyze(pd.concat([self.returns, future]), estimation_window=3)
        self.assertEqual(expected, actual)
        self.assertEqual(actual["estimation"], {"start": "2024-01-03", "end": "2024-01-05", "observations": 3})
        self.assertEqual(actual["rolling"][-1]["end"], "2024-01-05")

    def test_bad_dates_and_insufficient_windows_are_rejected(self):
        duplicate = pd.concat([self.returns.iloc[:1], self.returns])
        for returns in (duplicate, self.returns.iloc[::-1], self.returns.reset_index(drop=True)):
            with self.subTest(index=returns.index), self.assertRaises(ValueError):
                self.analyze(returns)
        for settings in ({"as_of": "2024-01-01"}, {"as_of": "2024-01-03"},
                         {"estimation_window": 1}, {"estimation_window": True},
                         {"rolling_window": 1}, {"rolling_window": 5},
                         {"correlation_threshold": 1.01}, {"correlation_threshold": np.nan}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.analyze(**settings)

    def test_invalid_weights_and_mismatched_tickers_are_rejected(self):
        for weights in ({}, {"AAA": 1}, {"AAA": 0.4, "BBB": 0.4, "CCC": 0.2},
                        {"AAA": 1.1, "BBB": -0.1}, {"AAA": np.nan, "BBB": 0.5},
                        {"AAA": 0.6, "BBB": 0.6}, {"AAA": True, "BBB": 0}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                self.analyze(weights=weights)
        with self.assertRaises(ValueError):
            self.analyze(self.returns[["AAA", "AAA"]])

    def test_invalid_returns_on_or_before_as_of_are_rejected(self):
        for value in (np.nan, np.inf, -1.1, "not-a-return", 0.01 + 0.02j):
            frame = self.returns.astype(object)
            frame.loc[frame.index[-1], "AAA"] = value
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                self.analyze(frame)
