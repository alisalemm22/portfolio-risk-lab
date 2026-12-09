import math
import unittest

import numpy as np
import pandas as pd

from src.backtest import run_backtest
from src.strategy import moving_average_signals


def price_bars(opens, closes):
    return pd.DataFrame(
        {"Open": opens, "Close": closes},
        index=pd.bdate_range("2024-01-02", periods=len(closes)),
        dtype=float,
    )


class MovingAverageTests(unittest.TestCase):
    def test_windows_use_price_levels_and_wait_for_full_history(self):
        closes = price_bars([10, 9, 12, 12, 6], [10, 9, 12, 12, 6])["Close"]
        signals = moving_average_signals(closes, short_window=2, long_window=3)
        np.testing.assert_allclose(signals["short_sma"], [np.nan, 9.5, 10.5, 12, 9])
        np.testing.assert_allclose(signals["long_sma"], [np.nan, np.nan, 31 / 3, 11, 10])
        self.assertTrue(signals["target"].iloc[:2].isna().all())
        self.assertEqual(signals["target"].iloc[2:].tolist(), [1, 1, 0])

    def test_defaults_use_twenty_and_fifty_sessions(self):
        bars = price_bars(range(1, 53), range(1, 53))
        result = run_backtest(bars)
        self.assertTrue(result.signals["short_sma"].iloc[:19].isna().all())
        self.assertEqual(result.signals["short_sma"].iloc[19], 10.5)
        self.assertTrue(result.signals["target"].iloc[:49].isna().all())
        self.assertEqual(result.signals["long_sma"].iloc[49], 25.5)
        self.assertEqual(result.strategy.daily.index.tolist(), bars.index[50:].tolist())


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        # The buy signal comes at a close of 12 and the entry gaps up to 20.
        # The sell signal comes at a close of 6 and the exit gaps down to 5.
        self.bars = price_bars([10, 9, 12, 20, 12, 5, 30], [10, 9, 12, 12, 6, 6, 30])

    def run_case(self, bars=None, **options):
        settings = {"short_window": 2, "long_window": 3, "starting_capital": 1000}
        return run_backtest(self.bars if bars is None else bars, **(settings | options))

    def test_next_open_execution_capture_of_overnight_gaps(self):
        result = self.run_case()
        trades = result.strategy.trades
        self.assertEqual(trades["side"].tolist(), ["buy", "sell"])
        self.assertEqual(trades["signal_date"].tolist(), self.bars.index[[2, 4]].tolist())
        self.assertEqual(trades["execution_date"].tolist(), self.bars.index[[3, 5]].tolist())
        self.assertEqual(trades["fill_price"].tolist(), [20, 5])
        np.testing.assert_allclose(result.strategy.daily["shares"], [50, 50, 0, 0])
        np.testing.assert_allclose(result.strategy.daily["cash"], [0, 0, 250, 250])
        np.testing.assert_allclose(result.strategy.daily["equity"], [600, 300, 250, 250])
        metrics = result.strategy.metrics
        daily_returns = [-0.4, -0.5, -1 / 6, 0]
        volatility = np.std(daily_returns, ddof=1) * math.sqrt(252)
        self.assertAlmostEqual(metrics["gross_return"], -0.75)
        self.assertAlmostEqual(metrics["net_return"], -0.75)
        self.assertAlmostEqual(metrics["max_drawdown"], -0.75)
        self.assertAlmostEqual(metrics["annualized_volatility"], volatility)
        self.assertAlmostEqual(metrics["sharpe_ratio"], np.mean(daily_returns) * 252 / volatility)
        self.assertAlmostEqual(metrics["turnover"], 2)
        self.assertEqual(metrics["trade_count"], 2)
        self.assertAlmostEqual(metrics["total_trading_costs"], 0)

    def test_fractional_shares_fees_slippage_and_cash_reconcile(self):
        result = self.run_case(fee_bps=100, slippage_bps=100)
        quantity = 1000 / (20.2 * 1.01)
        sale_proceeds = quantity * 4.95 * 0.99
        fees = [quantity * 20.2 * 0.01, quantity * 4.95 * 0.01]
        slippage = [quantity * 0.2, quantity * 0.05]
        trades = result.strategy.trades
        np.testing.assert_allclose(trades["shares"], [quantity, quantity])
        np.testing.assert_allclose(trades["fill_price"], [20.2, 4.95])
        np.testing.assert_allclose(trades["fee"], fees)
        np.testing.assert_allclose(trades["slippage_cost"], slippage)
        daily = result.strategy.daily
        self.assertTrue((daily["cash"] >= 0).all())
        self.assertTrue((daily["shares"] >= 0).all())
        np.testing.assert_allclose(daily["cash"], [0, 0, sale_proceeds, sale_proceeds], atol=1e-10)
        np.testing.assert_allclose(daily["equity"], daily["cash"] + daily["shares"] * self.bars["Close"].iloc[3:])
        self.assertAlmostEqual(result.strategy.metrics["gross_return"], -0.75)
        self.assertAlmostEqual(result.strategy.metrics["net_return"], sale_proceeds / 1000 - 1)
        self.assertAlmostEqual(result.strategy.metrics["total_trading_costs"], sum(fees + slippage))

    def test_benchmark_uses_same_starting_capital_dates_and_costs(self):
        result = self.run_case(fee_bps=100, slippage_bps=100)
        benchmark = result.benchmark
        self.assertTrue(benchmark.daily.index.equals(result.strategy.daily.index))
        pd.testing.assert_series_equal(benchmark.trades.iloc[0], result.strategy.trades.iloc[0])
        self.assertEqual(benchmark.trades["side"].tolist(), ["buy"])
        expected_equity = 1000 / (20.2 * 1.01) * 30
        self.assertAlmostEqual(benchmark.daily["equity"].iloc[-1], expected_equity)
        self.assertAlmostEqual(benchmark.metrics["gross_return"], 0.5)
        self.assertAlmostEqual(benchmark.metrics["net_return"], expected_equity / 1000 - 1)
        self.assertEqual(benchmark.metrics["trade_count"], 1)

    def test_missing_open_defers_trade_until_an_open_is_available(self):
        bars = self.bars.copy()
        bars.loc[bars.index[3], "Open"] = np.nan
        result = self.run_case(bars)
        for account in (result.strategy, result.benchmark):
            self.assertEqual(account.trades["execution_date"].iloc[0], bars.index[4])
            self.assertEqual(account.trades["fill_price"].iloc[0], 12)
            self.assertEqual(account.daily["shares"].iloc[0], 0)
            self.assertEqual(account.daily["cash"].iloc[0], 1000)

    def test_new_signal_can_supersede_unfilled_target(self):
        bars = self.bars.copy()
        bars.loc[bars.index[[3, 4]], "Open"] = np.nan
        result = self.run_case(bars)
        self.assertTrue(result.strategy.trades.empty)
        self.assertEqual(result.benchmark.trades["execution_date"].iloc[0], bars.index[5])

    def test_final_close_can_signal_without_creating_an_off_window_fill(self):
        result = self.run_case()
        self.assertEqual(result.signals["target"].iloc[-1], 1)
        self.assertEqual(result.strategy.daily["shares"].iloc[-1], 0)
        truncated = self.run_case(end=self.bars.index[4])
        self.assertEqual(truncated.signals["target"].iloc[-1], 0)
        self.assertEqual(truncated.strategy.trades["side"].tolist(), ["buy"])
        self.assertAlmostEqual(truncated.strategy.daily["equity"].iloc[-1], 300)

    def test_future_data_changes_cannot_rewrite_past_decisions(self):
        cutoff = self.bars.index[5]
        original = self.run_case()
        revised = self.bars.copy()
        revised.loc[revised.index > cutoff, ["Open", "Close"]] = [500, 1]
        changed = self.run_case(revised)
        pd.testing.assert_frame_equal(original.signals.loc[:cutoff], changed.signals.loc[:cutoff])
        for first, second in ((original.strategy, changed.strategy), (original.benchmark, changed.benchmark)):
            pd.testing.assert_frame_equal(first.daily.loc[:cutoff], second.daily.loc[:cutoff])
            pd.testing.assert_frame_equal(
                first.trades[first.trades["execution_date"] <= cutoff],
                second.trades[second.trades["execution_date"] <= cutoff],
            )
        self.assertNotEqual(original.signals["target"].iloc[-1], changed.signals["target"].iloc[-1])

    def test_no_trade_strategy_preserves_cash_and_undefined_sharpe(self):
        bars = price_bars([10, 9, 8, 7, 6], [10, 9, 8, 7, 6])
        result = self.run_case(bars)
        self.assertTrue(result.strategy.trades.empty)
        np.testing.assert_allclose(result.strategy.daily["cash"], [1000, 1000])
        np.testing.assert_allclose(result.strategy.daily["shares"], [0, 0])
        metrics = result.strategy.metrics
        for key in ("gross_return", "net_return", "max_drawdown", "annualized_volatility",
                    "turnover", "trade_count", "total_trading_costs"):
            self.assertEqual(metrics[key], 0)
        self.assertIsNone(metrics["sharpe_ratio"])

    def test_insufficient_warmup_or_evaluation_data_is_rejected(self):
        for bars, settings in ((self.bars.iloc[:3], {}), (self.bars.iloc[:4], {}),
                               (self.bars, {"start": self.bars.index[2]})):
            with self.subTest(rows=len(bars), settings=settings), self.assertRaises(ValueError):
                self.run_case(bars, **settings)

    def test_invalid_windows_capital_costs_and_prices_are_rejected(self):
        for settings in ({"short_window": 0}, {"short_window": 3}, {"long_window": 3.5},
                         {"starting_capital": 0}, {"starting_capital": np.inf},
                         {"fee_bps": -1}, {"slippage_bps": 10000}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.run_case(**settings)
        for column, value in (("Close", np.nan), ("Open", 0), ("Open", np.inf)):
            bars = self.bars.copy()
            bars.loc[bars.index[3], column] = value
            with self.subTest(column=column, value=value), self.assertRaises(ValueError):
                self.run_case(bars)
        for bars in (self.bars[["Close"]], self.bars.iloc[::-1],
                     pd.concat([self.bars.iloc[:1], self.bars])):
            with self.subTest(bars=bars), self.assertRaises(ValueError):
                self.run_case(bars)
