import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from src.data import get_daily_returns, load_data
from src.portfolio import calculate_metrics, calculate_portfolio_returns


class PortfolioReturnsTests(unittest.TestCase):
    def setUp(self):
        self.returns = pd.DataFrame({"AAPL": [0.10, -0.05], "MSFT": [0.02, 0.03]})
        self.weights = {"AAPL": 0.75, "MSFT": 0.25}

    def test_weights_follow_tickers_when_columns_are_shuffled(self):
        for columns in (["AAPL", "MSFT"], ["MSFT", "AAPL"]):
            with self.subTest(columns=columns):
                actual = calculate_portfolio_returns(self.returns[columns], self.weights)
                np.testing.assert_allclose(actual, [0.08, -0.03])

    def test_extra_columns_do_not_become_holdings(self):
        actual = calculate_portfolio_returns(self.returns.assign(SPY=0.9), self.weights)
        np.testing.assert_allclose(actual, [0.08, -0.03])

    def test_invalid_weights_are_rejected(self):
        cases = [
            ({}, "nonempty mapping"),
            ([0.75, 0.25], "nonempty mapping"),
            ({"AAPL": 0.75, "MSFT": 0.5}, "sum to 1"),
            ({"AAPL": 1.25, "MSFT": -0.25}, "finite and non-negative"),
            ({"AAPL": np.nan, "MSFT": 0.25}, "finite and non-negative"),
            ({"AAPL": np.inf, "MSFT": 0.25}, "finite and non-negative"),
        ]
        for weights, message in cases:
            with self.subTest(weights=weights), self.assertRaisesRegex(ValueError, message):
                calculate_portfolio_returns(self.returns, weights)

    def test_missing_and_duplicate_tickers_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Missing return data for tickers: MSFT"):
            calculate_portfolio_returns(self.returns[["AAPL"]], self.weights)
        with self.assertRaisesRegex(ValueError, "ticker columns must be unique"):
            calculate_portfolio_returns(self.returns[["AAPL", "AAPL"]], self.weights)

    def test_invalid_returns_are_rejected(self):
        for value in (np.nan, np.inf, -1.01):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_portfolio_returns(self.returns.assign(MSFT=value), self.weights)
        with self.assertRaisesRegex(ValueError, "At least two daily returns"):
            calculate_portfolio_returns(self.returns.iloc[:1], self.weights)


class RiskMetricsTests(unittest.TestCase):
    def test_drawdown_includes_starting_wealth(self):
        _, _, drawdown = calculate_metrics(pd.Series([-0.10, 0.0]))
        self.assertAlmostEqual(drawdown, -0.10)

    def test_drawdown_updates_after_a_new_peak(self):
        _, _, drawdown = calculate_metrics(pd.Series([0.20, -0.25, 0.10]))
        self.assertAlmostEqual(drawdown, -0.25)

    def test_sharpe_is_undefined_for_constant_returns(self):
        for value in (0.0, 0.01):
            with self.subTest(value=value):
                volatility, sharpe, _ = calculate_metrics(pd.Series([value] * 251))
                self.assertEqual(volatility, 0.0)
                self.assertIsNone(sharpe)

    def test_regular_volatility_and_sharpe(self):
        volatility, sharpe, _ = calculate_metrics(pd.Series([0.0, 0.02]))
        self.assertAlmostEqual(volatility, np.sqrt(252) * 0.02 / np.sqrt(2))
        self.assertAlmostEqual(sharpe, 252 * 0.01 / volatility)

    def test_metrics_reject_short_or_invalid_inputs(self):
        for values in ([], [0.01], [0.01, np.nan], [0.01, np.inf], [0.01, -1.01]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                calculate_metrics(pd.Series(values, dtype=float))


class PriceDataTests(unittest.TestCase):
    def test_missing_prices_are_not_filled_or_dropped(self):
        for value in (np.nan, np.inf, 0.0, -1.0):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Closing prices"):
                get_daily_returns(pd.DataFrame({"AAPL": [100.0, value, 110.0]}))

    def test_daily_returns_drop_only_the_first_row(self):
        prices = pd.DataFrame({"AAPL": [100.0, 110.0, 99.0]})
        actual = get_daily_returns(prices)
        self.assertEqual(actual.index.tolist(), [1, 2])
        np.testing.assert_allclose(actual["AAPL"], [0.10, -0.10])

    def test_short_price_history_has_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "At least two closing prices"):
            get_daily_returns(pd.DataFrame({"AAPL": [100.0]}))

    @patch("src.data.yf.download")
    def test_provider_must_return_closing_prices_for_every_ticker(self, download):
        cases = [
            pd.DataFrame({"AAPL": [100.0]}),
            pd.DataFrame({"AAPL": [100.0], "MSFT": [np.nan]}),
        ]
        for close in cases:
            with self.subTest(columns=close.columns.tolist()):
                download.return_value = pd.concat({"Close": close}, axis=1)
                with self.assertRaisesRegex(ValueError, "Missing closing prices for tickers: MSFT"):
                    load_data(["AAPL", "MSFT"], "2024-01-01", "2025-01-01")

    @patch("src.data.yf.download", return_value=pd.DataFrame())
    def test_empty_download_has_a_clear_error(self, download):
        with self.assertRaisesRegex(ValueError, "no closing prices"):
            load_data(["AAPL"], "2024-01-01", "2025-01-01")
