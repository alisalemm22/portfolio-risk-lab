"""Find the minimum covariance-adjusted shock that reaches a loss target."""

from collections.abc import Mapping
import math
from numbers import Real

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, minimize, nnls

from .factors import apply_factor_shock


CONDITION_LIMIT = 1e8
SYMMETRY_TOLERANCE = 1e-10
CONSTRAINT_TOLERANCE = 1e-8
STATIONARITY_TOLERANCE = 2e-5
NEAR_ZERO_EXPOSURE = 1e-12
SOLVER_FTOL = 1e-12
LINEAR_FEASIBILITY_TOLERANCE = 1e-9
MAX_ITERATIONS = 500


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{label} must be a finite number.")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be a finite number.") from error
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number.")
    return number


def _target_fraction(target, capital):
    if not isinstance(target, Mapping) or set(target) != {"value", "unit"}:
        raise ValueError("Target loss must declare value and unit.")
    value = _number(target["value"], "Target loss")
    if target["unit"] == "currency":
        value /= capital
    elif target["unit"] != "fraction":
        raise ValueError("Target loss unit must be fraction or currency.")
    if not 0 < value <= 1:
        raise ValueError("Target loss must be positive and at most the initial capital.")
    return value


def _covariance(model, factors, assumption):
    if assumption not in ("correlated", "independent"):
        raise ValueError("Covariance assumption must be correlated or independent.")
    records = model["factor_covariance"]
    if set(records) != set(factors) or any(set(records[key]) != set(factors) for key in factors):
        raise ValueError("Covariance factor labels must match the model factors exactly.")
    raw = np.array([[records[left][right] for right in factors] for left in factors], dtype=float)
    if not np.isfinite(raw).all() or (raw.diagonal() <= 0).any():
        raise ValueError("Factor covariance must have finite entries and strictly positive variances.")
    scales = np.sqrt(raw.diagonal())
    correlation = (raw / scales[:, None]) / scales[None, :]
    if not np.isfinite(correlation).all() or not np.allclose(
        correlation, correlation.T, atol=SYMMETRY_TOLERANCE, rtol=0,
    ):
        raise ValueError("Factor covariance must be symmetric in standardized coordinates.")
    correlation = (correlation + correlation.T) / 2
    spectrum = np.linalg.eigvalsh(correlation)
    rank = int(np.linalg.matrix_rank(correlation, hermitian=True))
    if rank != len(factors) or spectrum[0] <= 0:
        raise ValueError("Factor covariance is singular or not positive definite.")
    condition = float(spectrum[-1] / spectrum[0])
    if condition > CONDITION_LIMIT:
        raise ValueError("Factor covariance is too ill-conditioned for reliable optimization.")
    used = correlation if assumption == "correlated" else np.eye(len(factors))
    diagnostics = {
        "rank": rank,
        "standardized_condition_number": condition,
        "used_condition_number": condition if assumption == "correlated" else 1.0,
        "minimum_standardized_eigenvalue": float(spectrum[0]),
        "factor_standard_deviations": dict(zip(factors, scales.tolist(), strict=True)),
        "regularization": None,
    }
    return scales, used, diagnostics


def _constraints(bounds, units):
    if bounds is None:
        bounds = {}
    if not isinstance(bounds, Mapping) or set(bounds) - set(units):
        raise ValueError("Factor bounds must map known factors to bound specifications.")
    lower, upper, kinds = [], [], {}
    for name, unit in units.items():
        spec = bounds.get(name, {"unit": unit})
        allowed = {"unit", "min", "max", "direction", "fixed", "kind"}
        if not isinstance(spec, Mapping) or set(spec) - allowed or spec.get("unit") != unit:
            raise ValueError(f"Bounds for {name} must use unit {unit} and valid bound fields.")
        default = "absolute_return" if unit == "decimal_return" else "rate_change"
        kind = spec.get("kind", default)
        if kind not in ((default, "relative_spread") if unit == "decimal_return" else (default,)):
            raise ValueError(f"Invalid factor kind for {name} and unit {unit}.")
        low = _number(spec["min"], f"Minimum for {name}") if "min" in spec else -np.inf
        high = _number(spec["max"], f"Maximum for {name}") if "max" in spec else np.inf
        if kind == "absolute_return":
            if "min" in spec and low < -1:
                raise ValueError(f"Absolute return bounds for {name} cannot be below -100%.")
            low = max(low, -1.0)
        direction = spec.get("direction", "both")
        if direction not in ("both", "nonpositive", "nonnegative", "unchanged"):
            raise ValueError(f"Invalid shock direction for {name}.")
        if direction in ("nonnegative", "unchanged"):
            low = max(low, 0.0)
        if direction in ("nonpositive", "unchanged"):
            high = min(high, 0.0)
        if "fixed" in spec:
            fixed = _number(spec["fixed"], f"Fixed shock for {name}")
            low, high = max(low, fixed), min(high, fixed)
        if low > high:
            raise ValueError(f"Bounds, direction or fixed shock for {name} are contradictory.")
        lower.append(low)
        upper.append(high)
        kinds[name] = kind
    return np.array(lower), np.array(upper), kinds


def _solution(model, vector, scales, factors, precision, kinds, capital):
    shocks = {
        name: {"value": float(value), "unit": model["factor_units"][name]}
        for name, value in zip(factors, vector * scales, strict=True)
    }
    forward = apply_factor_shock(model, shocks, initial_capital=capital)
    # The Phase 3A unit describes arithmetic. Only absolute factors have a
    # -100% economic floor; decimal relative spreads can move past it.
    forward["domain_flags"] = [
        flag for flag in forward["domain_flags"]
        if flag["type"] != "factor_loss_beyond_100_percent"
        or kinds[flag["factor"]] != "relative_spread"
    ]
    squared = float(vector @ precision @ vector)
    if not math.isfinite(squared) or squared < 0:
        raise ValueError("Shock magnitude exceeds supported numerical precision.")
    return {
        "factor_shocks": shocks,
        "standardized_shocks": dict(zip(factors, vector.tolist(), strict=True)),
        "magnitude": math.sqrt(squared),
        "objective_value": 0.5 * squared,
        "achieved_loss_fraction": -forward["portfolio_return_impact"],
        "achieved_loss_amount": -forward["pnl"],
        "forward": forward,
    }


def _violations(vector, lower, upper, asset, exposure, target=None):
    violations = {
        "standardized_bounds": float(max(0, np.max(lower - vector), np.max(vector - upper))),
        "asset_floor": float(max(0, np.max(-asset @ vector - 1))),
    }
    if target is not None:
        violations["target_shortfall"] = float(max(0, target + exposure @ vector))
    return violations


def _active_constraints(vector, lower, upper, asset, exposure, target, factors, tickers):
    p = len(factors)
    normals, labels = [], []
    for index, name in enumerate(factors):
        axis = np.eye(p)[index]
        for bound, sign, label in ((lower[index], -1, "min"), (upper[index], 1, "max")):
            if np.isfinite(bound) and np.isclose(vector[index], bound, atol=1e-7, rtol=1e-8):
                normals.append(sign * axis)
                labels.append(f"factor:{name}:{label}")
    for row, ticker in zip(asset, tickers, strict=True):
        if np.isclose(row @ vector, -1, atol=1e-7, rtol=0):
            normals.append(-row)
            labels.append(f"asset:{ticker}:floor")
    if abs(exposure @ vector + target) <= min(1e-7, target * 1e-5):
        normals.append(exposure)
        labels.append("target_loss")
    return normals, labels


def _stationarity(normals, vector, precision, scaling):
    gradient = precision @ (vector / scaling)
    size = np.linalg.norm(gradient, ord=np.inf)
    if not size:
        return 0.0
    gradient = gradient / size
    if normals:
        rows = np.array(normals)
        rows = rows / np.max(np.abs(rows), axis=1)[:, None]
        normalized = rows / np.linalg.norm(rows, axis=1)[:, None]
        multipliers, _ = nnls(normalized.T, -gradient)
        gradient = gradient + normalized.T @ multipliers
    return float(np.linalg.norm(gradient, ord=np.inf))


def solve_reverse_stress(
    model, *, initial_capital, target_loss, factor_bounds=None, covariance_assumption="correlated",
):
    """Solve one loss target, independently checking feasibility and repricing."""
    capital = _number(initial_capital, "Initial capital")
    if capital <= 0:
        raise ValueError("Initial capital must be positive.")
    target = _target_fraction(target_loss, capital)
    target_tolerance = min(CONSTRAINT_TOLERANCE, target * 1e-6)
    factors = sorted(model["factor_units"])
    if not factors:
        raise ValueError("At least one factor is required.")
    units = {factor: model["factor_units"][factor] for factor in factors}
    scales, covariance, covariance_diagnostics = _covariance(model, factors, covariance_assumption)
    precision = np.linalg.solve(covariance, np.eye(len(factors)))
    raw_lower, raw_upper, kinds = _constraints(factor_bounds, units)
    with np.errstate(over="ignore"):
        lower, upper = raw_lower / scales, raw_upper / scales
    if (np.isfinite(raw_lower) & ~np.isfinite(lower)).any() or (np.isfinite(raw_upper) & ~np.isfinite(upper)).any():
        raise ValueError("Standardized factor bounds exceed supported numerical precision.")
    tickers = sorted(model["asset_models"])
    asset = np.array([[model["asset_models"][ticker]["betas"][f] for f in factors]
                      for ticker in tickers]) * scales
    exposure = np.array([model["portfolio_betas"][factor] for factor in factors]) * scales
    if not np.isfinite(asset).all() or not np.isfinite(exposure).all():
        raise ValueError("Modeled asset and portfolio exposures must be finite.")
    weights = np.array([model["weights"][ticker] for ticker in tickers], dtype=float)
    if (not np.isfinite(weights).all() or (weights < 0).any()
            or not np.isclose(weights.sum(), 1, atol=1e-9, rtol=0)
            or not np.allclose(weights @ asset, exposure, atol=1e-15, rtol=1e-10)):
        raise ValueError("Portfolio exposures must reconcile to the long-only asset weights.")
    exposure_scale = float(np.max(np.abs(exposure)))

    solver = {}
    result = {
        "status": "solver_failure",
        "reason": None,
        "target_loss_fraction": target,
        "target_loss_amount": target * capital,
        "maximum_loss_fraction": None,
        "maximum_loss_amount": None,
        "covariance_assumption": covariance_assumption,
        "covariance_diagnostics": covariance_diagnostics,
        "near_zero_exposure": exposure_scale <= NEAR_ZERO_EXPOSURE,
        "effective_factor_bounds": {
            name: {"unit": units[name], "kind": kinds[name],
                   "min": float(lo) if np.isfinite(lo) else None, "max": float(hi) if np.isfinite(hi) else None}
            for name, lo, hi in zip(factors, raw_lower, raw_upper, strict=True)
        },
        "unconstrained": None,
        "solution": None,
        "solver": solver,
        "binding_constraints": [],
        "constraint_violations": None,
        "tolerances": {
            "asset_and_standardized_bounds": CONSTRAINT_TOLERANCE,
            "loss_fraction": target_tolerance,
            "stationarity": STATIONARITY_TOLERANCE,
            "covariance_symmetry": SYMMETRY_TOLERANCE,
            "standardized_condition_limit": CONDITION_LIMIT,
            "linear_feasibility": LINEAR_FEASIBILITY_TOLERANCE,
            "near_zero_standardized_exposure": NEAR_ZERO_EXPOSURE,
            "slsqp_ftol": SOLVER_FTOL,
            "slsqp_max_iterations": MAX_ITERATIONS,
        },
    }
    # Normalize the loss direction before forming its quadratic denominator.
    # A small beta is exposed in the report but is not rounded to zero.
    direction = exposure / exposure_scale if exposure_scale else exposure
    if exposure_scale:
        weighted_direction = covariance @ direction
        analytic = -(target / exposure_scale) * weighted_direction / (direction @ weighted_direction)
        try:
            result["unconstrained"] = _solution(model, analytic, scales, factors, precision, kinds, capital)
        except (ValueError, OverflowError):
            result["unconstrained_warning"] = "Analytical reference exceeds supported numerical precision."

    # Preserve asset floors even when HiGHS would treat tiny coefficients as
    # zero. Row rescaling leaves the feasible set unchanged.
    nonzero_asset = asset[np.any(asset != 0, axis=1)]
    asset_scale = np.max(np.abs(nonzero_asset), axis=1)
    asset_rows = -nonzero_asset / asset_scale[:, None]
    with np.errstate(over="ignore"):
        asset_rhs = 1.0 / asset_scale
    if not np.isfinite(asset_rhs).all():
        return result | {"reason": "asset_constraints_exceed_numerical_precision"}
    try:
        linear = linprog(
            direction, A_ub=asset_rows, b_ub=asset_rhs,
            bounds=list(zip(lower, upper, strict=True)), method="highs",
            options={"primal_feasibility_tolerance": LINEAR_FEASIBILITY_TOLERANCE,
                     "dual_feasibility_tolerance": LINEAR_FEASIBILITY_TOLERANCE},
        )
    except (ValueError, RuntimeError, FloatingPointError, np.linalg.LinAlgError) as error:
        solver["feasibility"] = {"method": "highs", "status": None, "message": str(error)}
        return result | {"reason": "feasibility_solver_failed"}
    solver["feasibility"] = {"method": "highs", "status": int(linear.status),
                             "message": str(linear.message), "iterations": int(getattr(linear, "nit", 0) or 0)}
    if not linear.success:
        if linear.status == 2:
            return result | {"status": "infeasible", "reason": "financial_constraints_infeasible"}
        return result | {"reason": "feasibility_solver_failed"}
    worst = np.asarray(linear.x, dtype=float)
    if not np.isfinite(worst).all() or max(_violations(worst, lower, upper, asset, exposure).values()) > CONSTRAINT_TOLERANCE:
        return result | {"reason": "feasibility_solution_failed_validation"}
    maximum = float(-exposure @ worst)
    result.update(maximum_loss_fraction=maximum, maximum_loss_amount=maximum * capital)
    if maximum < target - target_tolerance:
        reason = "zero_exposure" if exposure_scale == 0 else "target_exceeds_maximum_loss"
        return result | {"status": "infeasible", "reason": reason}

    # When zero is feasible, the segment toward the LP solution stays in
    # the box and respects all asset floors. Start at its loss boundary.
    reference = worst
    if (lower <= 0).all() and (upper >= 0).all():
        reference = worst * min(1.0, target / maximum)
    if result["unconstrained"] is not None and (
        max(_violations(analytic, lower, upper, asset, exposure).values()) <= target_tolerance
    ):
        reference = analytic
    scaling = max(1.0, float(np.max(np.abs(reference))))
    rows = np.vstack([direction, asset_rows])
    # A target rounded just above the LP limit may still be met within
    # tolerance. Use that limit in the solver and validate the actual target.
    rhs = np.r_[-min(target, maximum) / exposure_scale, asset_rhs] / scaling
    try:
        optimum = minimize(
            lambda y: float(0.5 * y @ precision @ y),
            reference / scaling,
            jac=lambda y: precision @ y,
            bounds=Bounds(lower / scaling, upper / scaling),
            constraints=[LinearConstraint(rows, -np.inf, rhs)],
            method="SLSQP",
            options={"ftol": SOLVER_FTOL, "maxiter": MAX_ITERATIONS},
        )
    except (ValueError, RuntimeError, FloatingPointError, np.linalg.LinAlgError) as error:
        solver["optimization"] = {"method": "SLSQP", "status": None, "message": str(error)}
        return result | {"reason": "optimizer_failed"}
    solver["optimization"] = {"method": "SLSQP", "status": int(getattr(optimum, "status", 0)),
                               "message": str(optimum.message), "iterations": int(getattr(optimum, "nit", 0) or 0)}
    if not optimum.success:
        return result | {"reason": "optimizer_failed"}
    vector = np.asarray(optimum.x, dtype=float) * scaling
    if not np.isfinite(vector).all():
        return result | {"reason": "nonfinite_solution"}
    violations = _violations(vector, lower, upper, asset, exposure, target)
    result["constraint_violations"] = violations
    if (violations["target_shortfall"] > target_tolerance or violations["asset_floor"] > CONSTRAINT_TOLERANCE
            or violations["standardized_bounds"] > CONSTRAINT_TOLERANCE):
        return result | {"reason": "solution_failed_constraint_validation"}
    normals, labels = _active_constraints(vector, lower, upper, asset, exposure, target, factors, tickers)
    try:
        stationarity = _stationarity(normals, vector, precision, scaling)
    except (RuntimeError, ValueError, np.linalg.LinAlgError):
        return result | {"reason": "stationarity_check_failed"}
    solver["optimization"]["stationarity_residual"] = stationarity
    if not math.isfinite(stationarity) or stationarity > STATIONARITY_TOLERANCE:
        return result | {"reason": "solution_failed_optimality_validation"}
    try:
        priced = _solution(model, vector, scales, factors, precision, kinds, capital)
    except (ValueError, OverflowError):
        return result | {"reason": "forward_repricing_failed"}
    if (priced["achieved_loss_fraction"] < target - target_tolerance
            or any(value < -1 - CONSTRAINT_TOLERANCE for value in priced["forward"]["asset_return_impacts"].values())):
        return result | {"reason": "forward_repricing_failed_constraints"}
    return result | {"status": "success", "solution": priced, "binding_constraints": labels}
