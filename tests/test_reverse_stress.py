import copy
import json
import math
import unittest
from unittest.mock import patch

import numpy as np
from scipy.optimize import OptimizeResult

from src.reverse_stress import solve_reverse_stress


DECIMAL = "decimal_return"
BPS = "basis_points_change"


def factor_model(betas, covariance, *, units, weights=None):
    """Construct a Phase 3A result with controlled betas and covariance."""
    tickers = sorted(betas)
    factors = sorted(units)
    weights = weights or dict.fromkeys(tickers, 1 / len(tickers))
    matrix = np.asarray(covariance)
    scales = np.sqrt(matrix.diagonal())
    correlation = matrix / np.outer(scales, scales)

    def matrix_record(values):
        return {name: dict(zip(factors, row.tolist(), strict=True))
                for name, row in zip(factors, values, strict=True)}

    return {
        "estimation": {"start": "2024-01-02", "end": "2024-04-30",
                       "observations": 86, "residual_degrees_of_freedom": 85 - len(factors)},
        "factor_units": units,
        "weights": weights,
        "asset_models": {ticker: {"betas": betas[ticker]} for ticker in tickers},
        "portfolio_betas": {name: sum(weights[ticker] * betas[ticker][name] for ticker in tickers)
                            for name in factors},
        "factor_covariance": matrix_record(matrix),
        "factor_correlation": matrix_record(correlation),
        "factor_observed_ranges": {name: {"min": -float(scale) * 3, "max": float(scale) * 3}
                                   for name, scale in zip(factors, scales, strict=True)},
    }


def one_factor_model(beta=1):
    return factor_model({"AAA": {"EQUITY": beta}}, [[0.0004]], units={"EQUITY": DECIMAL})


def two_decimal_factors(beta_credit=1, beta_equity=1):
    return factor_model({"AAA": {"CREDIT": beta_credit, "EQUITY": beta_equity}},
                        [[0.0004, 0], [0, 0.0004]], units={"CREDIT": DECIMAL, "EQUITY": DECIMAL})


class ReverseStressTests(unittest.TestCase):
    def solve(self, model=None, *, target=0.1, target_unit="fraction", capital=10_000, **options):
        return solve_reverse_stress(
            one_factor_model() if model is None else model,
            initial_capital=capital, target_loss={"value": target, "unit": target_unit}, **options,
        )

    def assert_shock(self, result, name, value, unit=DECIMAL):
        shock = result["solution"]["factor_shocks"][name]
        self.assertEqual(shock["unit"], unit)
        self.assertAlmostEqual(shock["value"], value, places=6)

    def assert_feasible(self, result):
        for condition, violation in result["constraint_violations"].items():
            tolerance = (result["tolerances"]["loss_fraction"] if condition == "target_shortfall"
                         else result["tolerances"]["asset_and_standardized_bounds"])
            self.assertLessEqual(violation, tolerance)

    def test_analytical_one_factor_matches_forward_pnl_and_either_loss_unit(self):
        model = one_factor_model(beta=2)
        prior = copy.deepcopy(model)
        result = self.solve(model)
        monetary = self.solve(model, target=1_000, target_unit="currency")
        self.assertEqual(model, prior)
        self.assertEqual(result["status"], "success")
        self.assertEqual(monetary["status"], "success")
        self.assertAlmostEqual(result["target_loss_fraction"], 0.10)
        self.assertAlmostEqual(result["target_loss_amount"], 1_000)
        self.assert_shock(result, "EQUITY", -0.05)
        self.assertAlmostEqual(result["solution"]["magnitude"], 2.5)
        self.assertAlmostEqual(result["solution"]["standardized_shocks"]["EQUITY"], -2.5)
        self.assertAlmostEqual(result["solution"]["achieved_loss_fraction"], 0.1)
        self.assertAlmostEqual(result["solution"]["achieved_loss_amount"], 1_000)
        self.assertAlmostEqual(result["solution"]["forward"]["pnl"], -1_000)
        self.assertAlmostEqual(result["solution"]["forward"]["ending_value"], 9_000)
        self.assertAlmostEqual(result["unconstrained"]["magnitude"], 2.5)
        self.assertEqual(result["solution"], monetary["solution"])
        self.assert_feasible(result)

    def test_mixed_units_and_covariance_change_the_closed_form_solution(self):
        model = factor_model(
            {"AAA": {"EQUITY": 1, "YIELD": -0.0005}},
            [[0.0004, 0.1], [0.1, 100]],
            units={"EQUITY": DECIMAL, "YIELD": BPS},
        )
        correlated = self.solve(model, target=0.13)
        diagonal = self.solve(model, target=0.13, covariance_assumption="independent")
        self.assertEqual(correlated["status"], "success")
        self.assertEqual(diagonal["status"], "success")
        self.assert_shock(correlated, "EQUITY", -0.14)
        self.assert_shock(correlated, "YIELD", -20, BPS)
        self.assertAlmostEqual(correlated["solution"]["magnitude"], 0.13 / math.sqrt(0.000325))
        self.assert_shock(diagonal, "EQUITY", -0.13 * 0.0004 / 0.000425)
        self.assert_shock(diagonal, "YIELD", 0.13 * 0.05 / 0.000425, BPS)
        self.assertAlmostEqual(diagonal["solution"]["magnitude"], 0.13 / math.sqrt(0.000425))
        self.assertAlmostEqual(correlated["covariance_diagnostics"]["used_condition_number"], 3)
        self.assertAlmostEqual(diagonal["covariance_diagnostics"]["used_condition_number"], 1)
        for result in (correlated, diagonal):
            forward = result["solution"]["forward"]
            self.assertAlmostEqual(sum(forward["asset_pnl"].values()), -1_300)
            self.assertAlmostEqual(sum(forward["factor_pnl"].values()), -1_300)
            json.dumps(result, allow_nan=False)

    def test_changing_native_rate_units_preserves_standardized_shocks_and_magnitude(self):
        native = factor_model(
            {"AAA": {"EQUITY": 1, "YIELD": -0.0005}},
            [[0.0004, 0.1], [0.1, 100]], units={"EQUITY": DECIMAL, "YIELD": BPS},
        )
        rescaled = factor_model(
            {"AAA": {"EQUITY": 1, "YIELD": -5}},
            [[0.0004, 0.00001], [0.00001, 0.000001]], units={"EQUITY": DECIMAL, "YIELD": DECIMAL},
        )
        first = self.solve(native)["solution"]
        second = self.solve(rescaled)["solution"]
        self.assertAlmostEqual(first["factor_shocks"]["YIELD"]["value"] / 10_000,
                               second["factor_shocks"]["YIELD"]["value"])
        self.assertAlmostEqual(first["standardized_shocks"]["YIELD"],
                               second["standardized_shocks"]["YIELD"])
        self.assertAlmostEqual(first["magnitude"], second["magnitude"])
        self.assertAlmostEqual(first["achieved_loss_amount"], second["achieved_loss_amount"])

    def test_binding_factor_limit_forces_redistribution_to_other_factor(self):
        result = self.solve(
            two_decimal_factors(), target=0.20,
            factor_bounds={"EQUITY": {"unit": DECIMAL, "min": -0.05, "direction": "nonpositive"}},
        )
        self.assertEqual(result["status"], "success")
        self.assert_shock(result, "EQUITY", -0.05)
        self.assert_shock(result, "CREDIT", -0.15)
        self.assertAlmostEqual(result["solution"]["achieved_loss_amount"], 2_000)
        self.assertAlmostEqual(result["unconstrained"]["factor_shocks"]["EQUITY"]["value"], -0.10)
        self.assertGreater(result["solution"]["magnitude"], result["unconstrained"]["magnitude"])
        self.assertIn("factor:EQUITY:min", result["binding_constraints"])
        self.assert_feasible(result)

    def test_fixed_and_unchanged_factors_are_respected_including_forced_target_overshoot(self):
        result = self.solve(
            two_decimal_factors(),
            factor_bounds={"EQUITY": {"unit": DECIMAL, "fixed": -0.2},
                           "CREDIT": {"unit": DECIMAL, "direction": "unchanged"}},
        )
        self.assertEqual(result["status"], "success")
        self.assert_shock(result, "EQUITY", -0.20)
        self.assert_shock(result, "CREDIT", 0)
        self.assertAlmostEqual(result["solution"]["achieved_loss_fraction"], 0.2)
        self.assert_feasible(result)

    def test_asset_floor_rejects_unconstrained_loss_over_100_percent_and_reshapes_solution(self):
        model = factor_model(
            {"AAA": {"CREDIT": 0, "EQUITY": 4}, "BBB": {"CREDIT": 1, "EQUITY": 0}},
            [[0.0004, 0], [0, 0.0004]], units={"CREDIT": DECIMAL, "EQUITY": DECIMAL},
        )
        result = self.solve(model, target=0.65)
        self.assertEqual(result["status"], "success")
        self.assertLess(result["unconstrained"]["forward"]["asset_return_impacts"]["AAA"], -1)
        self.assert_shock(result, "EQUITY", -0.25)
        self.assert_shock(result, "CREDIT", -0.30)
        self.assertAlmostEqual(result["solution"]["forward"]["asset_return_impacts"]["AAA"], -1)
        self.assertAlmostEqual(result["solution"]["forward"]["asset_pnl"]["BBB"], -1_500)
        self.assertIn("asset:AAA:floor", result["binding_constraints"])
        self.assert_feasible(result)

    def test_infeasible_reports_exact_maximum_loss_under_lower_bound(self):
        result = self.solve(factor_bounds={"EQUITY": {"unit": DECIMAL, "min": -0.04}})
        self.assertEqual(result["status"], "infeasible")
        self.assertIsNone(result["solution"])
        self.assertAlmostEqual(result["maximum_loss_fraction"], 0.04)
        self.assertAlmostEqual(result["maximum_loss_amount"], 400)
        self.assertAlmostEqual(result["unconstrained"]["achieved_loss_fraction"], 0.1)

    def test_default_absolute_return_floor_and_relative_spread_exception(self):
        model = one_factor_model(beta=0.2)
        default = self.solve(model, target=0.30)
        relative = self.solve(
            model, target=0.30,
            factor_bounds={"EQUITY": {"unit": DECIMAL, "kind": "relative_spread"}},
        )
        self.assertEqual(default["status"], "infeasible")
        self.assertAlmostEqual(default["maximum_loss_fraction"], 0.2)
        self.assertEqual(relative["status"], "success")
        self.assert_shock(relative, "EQUITY", -1.5)
        self.assertAlmostEqual(relative["solution"]["achieved_loss_fraction"], 0.3)

    def test_zero_and_near_zero_exposures_do_not_fabricate_a_feasible_target(self):
        for beta in (0, 1e-12):
            with self.subTest(beta=beta):
                result = self.solve(one_factor_model(beta=beta))
                self.assertEqual(result["status"], "infeasible")
                self.assertIsNone(result["solution"])
                self.assertAlmostEqual(result["maximum_loss_fraction"], beta)
                self.assertTrue(result["near_zero_exposure"])

    def test_small_nonzero_exposure_still_enforces_asset_floor_after_row_scaling(self):
        model = factor_model({"AAA": {"EQUITY": 1e-7}}, [[0.0001]], units={"EQUITY": DECIMAL})
        result = self.solve(
            model, target=0.05, factor_bounds={"EQUITY": {"unit": DECIMAL, "kind": "relative_spread"}},
        )
        self.assertEqual(result["status"], "success")
        self.assertAlmostEqual(result["maximum_loss_fraction"], 1)
        self.assert_shock(result, "EQUITY", -500_000)
        self.assertAlmostEqual(result["solution"]["achieved_loss_amount"], 500)
        self.assert_feasible(result)

    def test_financial_constraints_are_infeasible_when_a_fixed_shock_breaks_asset_floor(self):
        result = self.solve(
            one_factor_model(beta=2), factor_bounds={"EQUITY": {"unit": DECIMAL, "fixed": -0.60}},
        )
        self.assertEqual(result["status"], "infeasible")
        self.assertEqual(result["reason"], "financial_constraints_infeasible")
        self.assertIsNone(result["maximum_loss_fraction"])
        self.assertIsNone(result["solution"])

    def test_invalid_targets_capital_and_constraints_fail(self):
        for target, unit, capital in ((0, "fraction", 10_000), (-1, "currency", 10_000),
                                      (True, "fraction", 10_000), (float("nan"), "fraction", 10_000),
                                      (0.1, "percent", 10_000), (0.1, "fraction", 0)):
            with self.subTest(target=target, unit=unit, capital=capital), self.assertRaises(ValueError):
                self.solve(target=target, target_unit=unit, capital=capital)
        for bounds in (
            {"UNKNOWN": {"unit": DECIMAL, "min": -0.1}},
            {"EQUITY": {"unit": BPS, "min": -0.1}},
            {"EQUITY": {"min": -0.1}},
            {"EQUITY": {"unit": DECIMAL, "min": 0.1, "max": -0.1}},
            {"EQUITY": {"unit": DECIMAL, "fixed": -0.1, "direction": "nonnegative"}},
            {"EQUITY": {"unit": DECIMAL, "direction": "sideways"}},
            {"EQUITY": {"unit": DECIMAL, "kind": "rate_change"}},
            {"EQUITY": {"unit": DECIMAL, "min": float("nan")}},
        ):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                self.solve(factor_bounds=bounds)

    def test_nonfinite_asymmetric_and_singular_covariance_are_rejected(self):
        for value in (
            [[float("inf"), 0], [0, 0.0004]],
            [[0.0004, 0.00005], [0, 0.0004]],
            [[0.0004, 0.0004], [0.0004, 0.0004]],
            [[0.0004, 0.0005], [0.0005, 0.0004]],
        ):
            model = two_decimal_factors()
            model["factor_covariance"] = dict(zip(["CREDIT", "EQUITY"],
                (dict(zip(["CREDIT", "EQUITY"], row)) for row in value)))
            with self.subTest(covariance=value), self.assertRaises(ValueError):
                self.solve(model)

    def test_ill_conditioned_positive_definite_covariance_is_rejected(self):
        variance = 0.0004
        covariance = variance * (1 - 1e-9)
        model = factor_model({"AAA": {"CREDIT": 1, "EQUITY": 1}},
                             [[variance, covariance], [covariance, variance]],
                             units={"CREDIT": DECIMAL, "EQUITY": DECIMAL})
        self.assertGreater(variance - covariance, 0)
        with self.assertRaisesRegex(ValueError, "ill-conditioned"):
            self.solve(model)

    def test_optimizer_failure_and_false_success_do_not_return_a_valid_solution(self):
        constrained = {"EQUITY": {"unit": DECIMAL, "min": -0.025}}
        for candidate in (
            OptimizeResult(success=False, status=9, message="Iteration limit", x=np.zeros(2), nit=1),
            OptimizeResult(success=True, status=0, message="False success", x=np.zeros(2), nit=1, fun=0.0),
        ):
            with self.subTest(candidate=candidate), patch("src.reverse_stress.minimize", return_value=candidate):
                result = self.solve(two_decimal_factors(), factor_bounds=constrained)
                self.assertEqual(result["status"], "solver_failure")
                self.assertIsNone(result["solution"])
                if candidate.success:
                    self.assertGreater(result["constraint_violations"]["target_shortfall"], 0)

    def test_feasible_but_unnecessarily_large_solver_success_fails_optimality_check(self):
        def feasible_but_nonoptimal(_objective, initial_guess, **_options):
            # Identical exposures mean reallocating both shocks into one factor
            # preserves the loss, with a strictly higher Euclidean magnitude.
            return OptimizeResult(success=True, status=0, message="False optimum",
                                  x=np.array([0, initial_guess.sum()]), nit=1)

        with patch("src.reverse_stress.minimize", side_effect=feasible_but_nonoptimal):
            result = self.solve(two_decimal_factors())
        self.assertEqual(result["status"], "solver_failure")
        self.assertEqual(result["reason"], "solution_failed_optimality_validation")
        self.assertIsNone(result["solution"])
        self.assert_feasible(result)

    def test_feasibility_solver_failure_remains_distinct_from_infeasibility(self):
        failure = OptimizeResult(success=False, status=4, message="Numerical trouble", x=None, nit=1)
        with patch("src.reverse_stress.linprog", return_value=failure):
            result = self.solve(two_decimal_factors())
        self.assertEqual(result["status"], "solver_failure")
        self.assertIsNone(result["solution"])

    def test_backend_exceptions_are_reported_as_solver_failures(self):
        for solver in ("linprog", "minimize"):
            with self.subTest(solver=solver), patch(f"src.reverse_stress.{solver}", side_effect=RuntimeError("backend")):
                result = self.solve(two_decimal_factors())
                self.assertEqual(result["status"], "solver_failure")
                self.assertIsNone(result["solution"])
