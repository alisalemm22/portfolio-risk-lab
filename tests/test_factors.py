import json
import math
import unittest

import numpy as np
import pandas as pd

from src.factors import apply_factor_shock, fit_factor_model


class FactorModelTests(unittest.TestCase):
    def setUp(self):
        index = pd.bdate_range("2024-01-02", periods=6)
        self.factors = pd.DataFrame({
            "MARKET": [-0.02, -0.01, 0, 0, 0.01, 0.02],
            "YIELD": [5, -10, 5, 5, -10, 5],
        }, index=index, dtype=float)
        residuals = np.array([0.001, -0.002, 0, 0, 0.002, -0.001])
        self.returns = pd.DataFrame({
            "AAA": 0.001 + 1.5 * self.factors["MARKET"] - 0.0002 * self.factors["YIELD"] + residuals,
            "BBB": -0.0005 + 0.5 * self.factors["MARKET"] + 0.0001 * self.factors["YIELD"],
        }, index=index)
        self.units = {"MARKET": "decimal_return", "YIELD": "basis_points_change"}
        self.weights = {"AAA": 0.6, "BBB": 0.4}

    def fit(self, asset_returns=None, factor_observations=None, weights=None, **settings):
        defaults = {"factor_units": self.units, "as_of": "2024-01-09", "estimation_window": 6}
        return fit_factor_model(
            self.returns if asset_returns is None else asset_returns,
            self.factors if factor_observations is None else factor_observations,
            self.weights if weights is None else weights,
            **(defaults | settings),
        )

    def test_known_intercepts_betas_residual_volatility_and_uncertainty(self):
        model = self.fit()
        self.assertEqual(model["estimation"], {
            "start": "2024-01-02", "end": "2024-01-09", "observations": 6,
            "residual_degrees_of_freedom": 3,
        })
        self.assertEqual(model["factor_units"], self.units)
        self.assertEqual(model["weights"], self.weights)
        aaa = model["asset_models"]["AAA"]
        bbb = model["asset_models"]["BBB"]
        self.assertAlmostEqual(aaa["intercept"], 0.001)
        self.assertAlmostEqual(aaa["betas"]["MARKET"], 1.5)
        self.assertAlmostEqual(aaa["betas"]["YIELD"], -0.0002)
        self.assertAlmostEqual(bbb["intercept"], -0.0005)
        self.assertAlmostEqual(bbb["betas"]["MARKET"], 0.5)
        self.assertAlmostEqual(bbb["betas"]["YIELD"], 0.0001)
        self.assertAlmostEqual(bbb["r_squared"], 1)
        self.assertAlmostEqual(bbb["residual_volatility"], 0)

        # Both factors have zero mean and are orthogonal to each other and to
        # AAA's residuals. This makes the three coefficient variances separable.
        residual_sse = 0.00001
        design_sums_of_squares = {"intercept": 6, "MARKET": 0.001, "YIELD": 300}
        mse = residual_sse / 3
        self.assertAlmostEqual(aaa["residual_volatility"], math.sqrt(mse))
        uncertainty = aaa["coefficient_standard_errors"]
        self.assertAlmostEqual(uncertainty["intercept"], math.sqrt(mse / design_sums_of_squares["intercept"]))
        for factor in self.units:
            self.assertAlmostEqual(uncertainty["betas"][factor], math.sqrt(mse / design_sums_of_squares[factor]))
        signal_sse = 1.5**2 * 0.001 + 0.0002**2 * 300
        expected_fit = signal_sse / (signal_sse + residual_sse)
        self.assertAlmostEqual(aaa["r_squared"], expected_fit)
        self.assertAlmostEqual(aaa["adjusted_r_squared"], 1 - (1 - expected_fit) * 5 / 3)

    def test_portfolio_loadings_and_factor_diagnostics_on_the_same_sample(self):
        model = self.fit()
        self.assertAlmostEqual(model["portfolio_betas"]["MARKET"], 0.6 * 1.5 + 0.4 * 0.5)
        self.assertAlmostEqual(model["portfolio_betas"]["YIELD"], -0.6 * 0.0002 + 0.4 * 0.0001)
        covariance = model["factor_covariance"]
        self.assertAlmostEqual(covariance["MARKET"]["MARKET"], 0.001 / 5)
        self.assertAlmostEqual(covariance["YIELD"]["YIELD"], 300 / 5)
        self.assertAlmostEqual(covariance["MARKET"]["YIELD"], 0)
        self.assertAlmostEqual(covariance["YIELD"]["MARKET"], 0)
        self.assertAlmostEqual(model["factor_correlation"]["MARKET"]["YIELD"], 0)
        self.assertEqual(model["factor_observed_ranges"], {
            "MARKET": {"min": -0.02, "max": 0.02},
            "YIELD": {"min": -10, "max": 5},
        })
        diagnostics = model["diagnostics"]
        self.assertFalse(diagnostics["high_multicollinearity"])
        self.assertTrue(math.isfinite(diagnostics["condition_number"]))
        for vif in diagnostics["variance_inflation_factors"].values():
            self.assertAlmostEqual(vif, 1)

    def test_intercept_uncertainty_accounts_for_nonzero_factor_mean(self):
        factors = self.factors.assign(MARKET=self.factors["MARKET"] + 0.03)
        base = self.fit()["asset_models"]["AAA"]
        shifted = self.fit(factor_observations=factors)["asset_models"]["AAA"]
        self.assertAlmostEqual(shifted["intercept"], 0.001 - 0.03 * 1.5)
        self.assertAlmostEqual(shifted["betas"]["MARKET"], base["betas"]["MARKET"])
        self.assertAlmostEqual(shifted["residual_volatility"], base["residual_volatility"])
        self.assertAlmostEqual(
            shifted["coefficient_standard_errors"]["intercept"],
            math.sqrt((0.00001 / 3) * (1 / 6 + 0.03**2 / 0.001)),
        )

    def test_near_collinearity_is_flagged_without_rejecting_a_full_rank_fit(self):
        factors = self.factors.assign(YIELD=1000 * self.factors["MARKET"] + 0.001 * self.factors["YIELD"])
        model = self.fit(factor_observations=factors)
        self.assertTrue(model["diagnostics"]["high_multicollinearity"])
        self.assertGreater(model["diagnostics"]["variance_inflation_factors"]["YIELD"], 10)

    def test_constant_asset_return_has_undefined_fit_quality(self):
        model = self.fit(asset_returns=self.returns.assign(AAA=0.005))
        asset = model["asset_models"]["AAA"]
        self.assertAlmostEqual(asset["intercept"], 0.005)
        self.assertIsNone(asset["r_squared"])
        self.assertIsNone(asset["adjusted_r_squared"])
        self.assertAlmostEqual(asset["residual_volatility"], 0)
        json.dumps(model, allow_nan=False)

    def test_estimation_window_uses_latest_aligned_rows_through_as_of(self):
        earlier = pd.Timestamp("2023-12-29")
        earlier_return = pd.DataFrame({"AAA": [-0.5], "BBB": [0.5]}, index=[earlier])
        earlier_factor = pd.DataFrame({"MARKET": [0.25], "YIELD": [-80]}, index=[earlier])
        actual = self.fit(pd.concat([earlier_return, self.returns]), pd.concat([earlier_factor, self.factors]))
        self.assertEqual(actual, self.fit())

    def test_invalid_values_after_as_of_do_not_change_estimates(self):
        later = pd.Timestamp("2024-01-10")
        future_returns = pd.DataFrame({"AAA": ["unknown"], "BBB": [float("-inf")]}, index=[later])
        future_factors = pd.DataFrame(
            {"MARKET": [float("nan")], "YIELD": ["unknown"]}, index=[later + pd.Timedelta(days=1)],
        )
        expected = self.fit()
        actual = self.fit(pd.concat([self.returns, future_returns]), pd.concat([self.factors, future_factors]))
        self.assertEqual(actual, expected)

    def test_ticker_factor_and_weight_order_do_not_affect_serialized_results(self):
        original = self.fit()
        reordered = self.fit(
            self.returns[["BBB", "AAA"]], self.factors[["YIELD", "MARKET"]],
            {"BBB": 0.4, "AAA": 0.6},
            factor_units={"YIELD": "basis_points_change", "MARKET": "decimal_return"},
        )
        self.assertEqual(json.dumps(original, sort_keys=True, allow_nan=False),
                         json.dumps(reordered, sort_keys=True, allow_nan=False))

    def test_missing_data_in_window_including_missing_session_is_rejected(self):
        for returns, factors in (
            (self.returns.drop(self.returns.index[2]), self.factors),
            (self.returns, self.factors.drop(self.factors.index[2])),
            (self.returns.assign(AAA=np.nan), self.factors),
            (self.returns, self.factors.assign(YIELD=np.nan)),
            (self.returns.assign(AAA=np.inf), self.factors),
            (self.returns, self.factors.assign(YIELD="not a change")),
            (self.returns.assign(AAA=-1.1), self.factors),
        ):
            with self.subTest(returns=returns.shape, factors=factors.shape), self.assertRaises(ValueError):
                self.fit(returns, factors)

    def test_rejects_undefined_factor_units_invalid_dates_and_weight_mismatches(self):
        for units in ({"MARKET": "decimal_return"}, self.units | {"extra": "decimal_return"},
                      self.units | {"YIELD": "percent"}):
            with self.subTest(units=units), self.assertRaises(ValueError):
                self.fit(factor_units=units)
        for returns, factors in (
            (self.returns.iloc[::-1], self.factors),
            (self.returns, pd.concat([self.factors.iloc[:1], self.factors])),
            (self.returns[["AAA", "AAA"]], self.factors),
        ):
            with self.subTest(returns=returns.shape, factors=factors.shape), self.assertRaises(ValueError):
                self.fit(returns, factors)
        for weights in ({"AAA": 1}, {"AAA": 0.6, "BBB": 0.6},
                        {"AAA": 1.1, "BBB": -0.1}, {"AAA": 0.6, "BBB": np.nan}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                self.fit(weights=weights)

    def test_rejects_insufficient_observations_constant_and_exact_collinear_factors(self):
        for settings in ({"estimation_window": 3}, {"estimation_window": 7}, {"as_of": "2024-01-04"}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.fit(**settings)
        for factors in (self.factors.assign(YIELD=2),
                        self.factors.assign(YIELD=2 + 100 * self.factors["MARKET"])):
            with self.subTest(factors=factors.shape), self.assertRaises(ValueError):
                self.fit(factor_observations=factors)

    def test_multiple_shocks_use_native_units_and_reconcile_asset_and_factor_pnl(self):
        shocks = {
            "MARKET": {"value": -0.01, "unit": "decimal_return"},
            "YIELD": {"value": 5, "unit": "basis_points_change"},
        }
        result = apply_factor_shock(self.fit(), shocks, initial_capital=10_000)
        # AAA and BBB respond by −1.6% and −0.45%, with no intercept term.
        self.assertAlmostEqual(result["asset_return_impacts"]["AAA"], -0.016)
        self.assertAlmostEqual(result["asset_return_impacts"]["BBB"], -0.0045)
        self.assertAlmostEqual(result["portfolio_return_impact"], -0.0114)
        self.assertAlmostEqual(result["asset_pnl"]["AAA"], -96)
        self.assertAlmostEqual(result["asset_pnl"]["BBB"], -18)
        self.assertAlmostEqual(result["factor_pnl"]["MARKET"], -110)
        self.assertAlmostEqual(result["factor_pnl"]["YIELD"], -4)
        self.assertAlmostEqual(result["pnl"], -114)
        self.assertAlmostEqual(result["ending_value"], 9886)
        self.assertAlmostEqual(result["pnl"], sum(result["asset_pnl"].values()))
        self.assertAlmostEqual(result["pnl"], sum(result["factor_pnl"].values()))
        self.assertEqual(result["domain_flags"], [])

    def test_omitted_shocks_are_zero_and_extreme_losses_are_flagged_without_clipping(self):
        shock = {"MARKET": {"value": -0.95, "unit": "decimal_return"}}
        result = apply_factor_shock(self.fit(), shock, initial_capital=10_000)
        self.assertEqual(result["factor_pnl"]["YIELD"], 0)
        self.assertAlmostEqual(result["asset_return_impacts"]["AAA"], -1.425)
        self.assertAlmostEqual(result["portfolio_return_impact"], -1.045)
        self.assertAlmostEqual(result["ending_value"], -450)
        self.assertIn({"type": "factor_outside_estimation_range", "factor": "MARKET"}, result["domain_flags"])
        self.assertIn({"type": "asset_loss_beyond_100_percent", "ticker": "AAA"}, result["domain_flags"])
        self.assertIn({"type": "nonpositive_ending_equity"}, result["domain_flags"])
        json.dumps(result, allow_nan=False)

    def test_zero_shocks_leave_equity_unchanged_even_when_intercepts_are_nonzero(self):
        model = self.fit()
        result = apply_factor_shock(model, {}, initial_capital=10_000)
        self.assertEqual(result["portfolio_return_impact"], 0)
        self.assertEqual(result["asset_return_impacts"], {"AAA": 0, "BBB": 0})
        self.assertEqual(result["pnl"], 0)
        self.assertEqual(result["ending_value"], 10_000)
        self.assertEqual(result["domain_flags"], [])

    def test_shocks_reject_unit_mismatches_unknown_factors_and_invalid_capital(self):
        for shocks in (
            {"YIELD": {"value": 25, "unit": "decimal_return"}},
            {"UNKNOWN": {"value": 0.05, "unit": "decimal_return"}},
            {"MARKET": {"value": float("nan"), "unit": "decimal_return"}},
            {"MARKET": {"value": True, "unit": "decimal_return"}},
            {"MARKET": {"value": -0.01}},
        ):
            with self.subTest(shocks=shocks), self.assertRaises(ValueError):
                apply_factor_shock(self.fit(), shocks, initial_capital=10_000)
        for capital in (0, -10, float("inf"), True):
            with self.subTest(capital=capital), self.assertRaises(ValueError):
                apply_factor_shock(self.fit(), {}, initial_capital=capital)
