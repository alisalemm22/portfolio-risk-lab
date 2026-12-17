from datetime import date
import json
import unittest

import numpy as np
import pandas as pd

from src.stress import replay_scenario


def prices_frame(columns):
    return pd.DataFrame(
        columns,
        index=pd.bdate_range("2024-01-02", periods=len(next(iter(columns.values())))),
        dtype=float,
    )


class ScenarioReplayTests(unittest.TestCase):
    def setUp(self):
        self.prices = prices_frame({"AAA": [100, 120, 60, 120], "BBB": [100] * 4})
        self.weights = {"AAA": 0.5, "BBB": 0.5}

    def replay(self, prices=None, weights=None, **settings):
        defaults = {
            "initial_capital": 1000,
            "exposure_as_of": "2025-01-15",
            "start": "2024-01-03",
            "end": "2024-01-05",
            "policy": "buy_and_hold",
        }
        return replay_scenario(
            self.prices if prices is None else prices,
            self.weights if weights is None else weights,
            **(defaults | settings),
        )

    def test_buy_and_hold_accounting_keeps_share_counts_fixed(self):
        result = self.replay()
        for key, expected in {
            "exposure_as_of": "2025-01-15",
            "initial_price_date": "2024-01-02",
            "first_return_date": "2024-01-03",
            "last_return_date": "2024-01-05",
            "observations": 3,
            "policy": "buy_and_hold",
            "benchmark": None,
        }.items():
            self.assertEqual(result[key], expected)
        account = result["portfolio"]
        # Five shares of each asset, with AAA worth 500, 600, 300, then 600.
        self.assertEqual(account["starting_value"], 1000)
        self.assertAlmostEqual(account["ending_value"], 1100)
        self.assertAlmostEqual(account["cumulative_return"], 0.10)
        self.assertAlmostEqual(account["pnl"], 100)
        self.assertAlmostEqual(account["asset_pnl"]["AAA"], 100)
        self.assertAlmostEqual(account["asset_pnl"]["BBB"], 0)
        self.assertAlmostEqual(sum(account["asset_pnl"].values()), account["pnl"])
        self.assertAlmostEqual(account["ending_weights"]["AAA"], 600 / 1100)
        self.assertAlmostEqual(account["ending_weights"]["BBB"], 500 / 1100)
        self.assertAlmostEqual(sum(account["ending_weights"].values()), 1)
        self.assertEqual(account["largest_loss_contributors"], [])
        self.assertEqual([entry["date"] for entry in account["daily"]], [
            "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
        ])
        np.testing.assert_allclose([entry["equity"] for entry in account["daily"]], [1000, 1100, 800, 1100])
        np.testing.assert_allclose(
            [entry["daily_return"] for entry in account["daily"][1:]],
            [0.1, 800 / 1100 - 1, 1100 / 800 - 1],
        )
        self.assertIsNone(account["daily"][0]["daily_return"])
        self.assertAlmostEqual(account["worst_daily_return"], 800 / 1100 - 1)
        self.assertEqual(account["worst_daily_return_date"], "2024-01-04")

    def test_daily_rebalancing_resets_weights_before_each_interval(self):
        result = self.replay(policy="daily_rebalanced")
        account = result["portfolio"]
        # The portfolio earns half of AAA's +20%, -50%, +100% in each interval.
        np.testing.assert_allclose(
            [entry["equity"] for entry in account["daily"]], [1000, 1100, 825, 1237.5],
        )
        np.testing.assert_allclose(
            [entry["daily_return"] for entry in account["daily"][1:]], [0.10, -0.25, 0.50],
        )
        self.assertAlmostEqual(account["cumulative_return"], 0.2375)
        self.assertAlmostEqual(account["pnl"], 237.5)
        self.assertAlmostEqual(account["asset_pnl"]["AAA"], 100 - 275 + 412.5)
        self.assertAlmostEqual(account["asset_pnl"]["BBB"], 0)
        self.assertAlmostEqual(sum(account["asset_pnl"].values()), account["pnl"])
        # At the final close, AAA has doubled from its half of the prior NAV.
        self.assertAlmostEqual(account["ending_weights"]["AAA"], 2 / 3)
        self.assertAlmostEqual(account["ending_weights"]["BBB"], 1 / 3)
        self.assertAlmostEqual(sum(account["ending_weights"].values()), 1)

    def test_reported_drawdown_and_exact_recovery_dates_for_each_policy(self):
        for policy, drawdown in (("buy_and_hold", 800 / 1100 - 1), ("daily_rebalanced", -0.25)):
            with self.subTest(policy=policy):
                account = self.replay(policy=policy)["portfolio"]
                self.assertAlmostEqual(account["max_drawdown"], drawdown)
                np.testing.assert_allclose(
                    [entry["drawdown"] for entry in account["daily"]], [0, 0, drawdown, 0],
                )
                self.assertEqual(account["peak_date"], "2024-01-03")
                self.assertEqual(account["trough_date"], "2024-01-04")
                self.assertEqual(account["recovery_date"], "2024-01-05")
                self.assertEqual(account["recovery_status"], "recovered")
                self.assertEqual(account["peak_to_recovery_sessions"], 2)
                self.assertEqual(account["trough_to_recovery_sessions"], 1)

    def test_one_session_first_day_loss_has_starting_peak_and_ranked_losers(self):
        prices = prices_frame({"AAA": [100, 80], "BBB": [100, 90], "CCC": [100, 110]})
        for policy in ("buy_and_hold", "daily_rebalanced"):
            with self.subTest(policy=policy):
                result = self.replay(prices, {"AAA": 0.5, "BBB": 0.3, "CCC": 0.2},
                                     end="2024-01-03", policy=policy)
                self.assertEqual(result["observations"], 1)
                account = result["portfolio"]
                self.assertAlmostEqual(account["ending_value"], 890)
                self.assertAlmostEqual(account["max_drawdown"], -0.11)
                self.assertAlmostEqual(account["worst_daily_return"], -0.11)
                self.assertAlmostEqual(account["asset_pnl"]["CCC"], 20)
                self.assertAlmostEqual(sum(account["asset_pnl"].values()), -110)
                self.assertEqual(account["peak_date"], "2024-01-02")
                self.assertEqual(account["trough_date"], "2024-01-03")
                self.assertEqual(account["recovery_status"], "unrecovered")
                self.assertIsNone(account["recovery_date"])
                self.assertIsNone(account["peak_to_recovery_sessions"])
                self.assertIsNone(account["trough_to_recovery_sessions"])
                losers = account["largest_loss_contributors"]
                self.assertEqual([item["ticker"] for item in losers], ["AAA", "BBB"])
                np.testing.assert_allclose([item["pnl"] for item in losers], [-100, -30])

    def test_drawdown_uses_latest_tied_peak_and_earliest_deepest_trough(self):
        prices = prices_frame({"AAA": [100, 110, 110, 90, 90, 110]})
        account = self.replay(prices, {"AAA": 1}, end="2024-01-09")["portfolio"]
        self.assertAlmostEqual(account["max_drawdown"], 90 / 110 - 1)
        self.assertEqual(account["peak_date"], "2024-01-04")
        self.assertEqual(account["trough_date"], "2024-01-05")
        self.assertEqual(account["recovery_date"], "2024-01-09")
        self.assertEqual(account["peak_to_recovery_sessions"], 3)
        self.assertEqual(account["trough_to_recovery_sessions"], 2)

    def test_no_drawdown_does_not_invent_episode_dates(self):
        prices = prices_frame({"AAA": [100, 108, 108, 115]})
        account = self.replay(prices, {"AAA": 1})["portfolio"]
        self.assertAlmostEqual(account["max_drawdown"], 0)
        self.assertEqual(account["recovery_status"], "no_drawdown")
        for name in ("peak_date", "trough_date", "recovery_date",
                     "peak_to_recovery_sessions", "trough_to_recovery_sessions"):
            self.assertIsNone(account[name])

    def test_flat_prices_with_rounded_allocations_do_not_create_phantom_drawdown(self):
        prices = prices_frame({"AAA": [100] * 4, "BBB": [120] * 4, "CCC": [70] * 4})
        weights = {"AAA": 1 / 11, "BBB": 4 / 11, "CCC": 6 / 11}
        account = self.replay(prices, weights)["portfolio"]
        self.assertAlmostEqual(account["pnl"], 0)
        self.assertEqual(account["max_drawdown"], 0)
        self.assertEqual(account["recovery_status"], "no_drawdown")
        self.assertIsNone(account["peak_date"])
        self.assertIsNone(account["recovery_date"])
        self.assertEqual(account["largest_loss_contributors"], [])

    def test_accepts_calendar_date_objects_for_all_dates(self):
        result = self.replay(
            exposure_as_of=date(2025, 1, 15), start=date(2024, 1, 3), end=date(2024, 1, 5),
        )
        self.assertEqual(result, self.replay())

    def test_benchmark_is_buy_and_hold_on_same_dates_and_capital(self):
        prices = self.prices.assign(SPY=[50, 52, 44, 55])
        for ticker, expected_path in (("AAA", [1000, 1200, 600, 1200]),
                                      ("SPY", [1000, 1040, 880, 1100])):
            with self.subTest(ticker=ticker):
                result = self.replay(prices, policy="daily_rebalanced", benchmark=ticker)
                benchmark = result["benchmark"]
                self.assertEqual(benchmark["starting_value"], 1000)
                self.assertEqual([entry["date"] for entry in benchmark["daily"]],
                                 [entry["date"] for entry in result["portfolio"]["daily"]])
                np.testing.assert_allclose([entry["equity"] for entry in benchmark["daily"]], expected_path)
                self.assertAlmostEqual(benchmark["ending_value"], expected_path[-1])
                self.assertAlmostEqual(benchmark["pnl"], benchmark["asset_pnl"][ticker])
                self.assertEqual(benchmark["ending_weights"], {ticker: 1})

    def test_reordering_columns_and_weights_preserves_deterministic_report(self):
        expected = self.replay(policy="daily_rebalanced")
        actual = self.replay(self.prices[["BBB", "AAA"]], {"BBB": 0.5, "AAA": 0.5},
                             policy="daily_rebalanced")
        self.assertEqual(
            json.dumps(expected, sort_keys=True, allow_nan=False),
            json.dumps(actual, sort_keys=True, allow_nan=False),
        )

    def test_only_baseline_and_scenario_prices_affect_financial_results(self):
        earlier = pd.DataFrame({"AAA": ["invalid"], "BBB": [0]}, index=pd.to_datetime(["2023-12-29"]))
        later = pd.DataFrame({"AAA": [np.nan], "BBB": [np.inf]}, index=pd.to_datetime(["2024-01-08"]))
        padded = pd.concat([earlier, self.prices, later])
        self.assertEqual(self.replay(), self.replay(padded))

    def test_invalid_prices_inside_the_scenario_or_at_baseline_fail(self):
        for row, value in ((0, np.nan), (1, 0), (2, -10), (3, np.inf), (3, "invalid")):
            prices = self.prices.astype(object)
            prices.iloc[row, 0] = value
            with self.subTest(row=row, value=value), self.assertRaises(ValueError):
                self.replay(prices)
        prices = self.prices.assign(SPY=[50, 52, np.nan, 55])
        with self.assertRaises(ValueError):
            self.replay(prices, benchmark="SPY")

    def test_invalid_dates_and_missing_baseline_fail(self):
        for settings in ({"start": "2024-01-02"}, {"end": "2024-01-06"},
                         {"start": "2024-01-06", "end": "2024-01-09"},
                         {"start": "2024-01-05", "end": "2024-01-04"}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.replay(**settings)
        for prices in (self.prices.iloc[::-1], pd.concat([self.prices.iloc[:1], self.prices]),
                       self.prices.reset_index(drop=True)):
            with self.subTest(index=prices.index), self.assertRaises(ValueError):
                self.replay(prices)

    def test_invalid_weights_capital_policy_and_missing_tickers_fail(self):
        for weights in ({}, {"AAA": 0.5, "BBB": 0.7}, {"AAA": 1.1, "BBB": -0.1},
                        {"AAA": np.nan, "BBB": 0.5}, {"AAA": 0.5, "MISSING": 0.5}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                self.replay(weights=weights)
        for settings in ({"initial_capital": 0}, {"initial_capital": True},
                         {"initial_capital": np.inf}, {"policy": "monthly"},
                         {"benchmark": "MISSING"}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.replay(**settings)
