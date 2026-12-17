"""Fit daily linear factor exposures and price incremental single-period shocks."""

from collections.abc import Mapping
from datetime import date
import math
from numbers import Integral, Real

import numpy as np
import pandas as pd

from .portfolio import align_portfolio_inputs
from .strategy import validate_sessions


FACTOR_UNITS = ("decimal_return", "basis_points_change")
CONDITION_WARNING = 30.0
VIF_WARNING = 10.0
RECONCILIATION_RELATIVE_TOLERANCE = 1e-10
RECONCILIATION_CAPITAL_TOLERANCE = 1e-12


def _frame(values, label):
    if (not isinstance(values, pd.DataFrame) or not values.columns.is_unique
            or not len(values.columns)
            or any(not isinstance(key, str) or not key.strip() for key in values.columns)):
        raise ValueError(f"{label} must be a table with unique named columns.")
    validate_sessions(values.index)


def _matrix_records(values, keys):
    return {
        name: dict(zip(keys, row.tolist(), strict=True))
        for name, row in zip(keys, values, strict=True)
    }


def fit_factor_model(
    asset_returns, factor_observations, weights, *, factor_units, as_of, estimation_window,
):
    """Fit simultaneous factors with an intercept and unit-aware coefficients."""
    _frame(asset_returns, "Asset returns")
    _frame(factor_observations, "Factor observations")
    if not isinstance(weights, Mapping) or set(weights) != set(asset_returns.columns):
        raise ValueError("Asset tickers must match the portfolio weight keys exactly.")
    if not isinstance(factor_units, Mapping) or set(factor_units) != set(factor_observations.columns):
        raise ValueError("Factor units must name each factor exactly once.")
    if any(unit not in FACTOR_UNITS for unit in factor_units.values()):
        raise ValueError("Factor units must be decimal_return or basis_points_change.")
    if not isinstance(as_of, (str, date, np.datetime64)):
        raise ValueError("An explicit as-of date is required.")
    cutoff = pd.Timestamp(as_of)
    validate_sessions(pd.DatetimeIndex([cutoff]))
    factors = sorted(factor_units)
    tickers = sorted(weights)
    minimum = len(factors) + 2  # intercept, one coefficient per factor, and residual freedom
    if (isinstance(estimation_window, bool) or not isinstance(estimation_window, Integral)
            or estimation_window < minimum):
        raise ValueError(f"Estimation window needs at least {minimum} observations for this model.")
    assets = asset_returns.loc[:cutoff]
    observations = factor_observations.loc[:cutoff]
    if not assets.index.equals(observations.index):
        raise ValueError("Asset and factor observation dates through the as-of date must align exactly.")
    if len(assets) < estimation_window:
        raise ValueError("Insufficient aligned observations through the as-of date.")

    selected = observations.iloc[-estimation_window:][factors].apply(pd.to_numeric)
    if np.iscomplexobj(selected.to_numpy()) or any(pd.api.types.is_bool_dtype(t) for t in selected.dtypes):
        raise ValueError("Factor observations must be real numbers.")
    x = selected.to_numpy(dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("Factor observations must be finite with no missing values.")
    sample = assets.iloc[-estimation_window:][tickers].apply(pd.to_numeric)
    aligned, weights_series = align_portfolio_inputs(sample, {ticker: weights[ticker] for ticker in tickers})
    y = aligned.to_numpy()
    n, p = x.shape
    dof = n - p - 1

    x_mean = x.mean(axis=0)
    x_centered = x - x_mean
    scale = np.linalg.norm(x_centered, axis=0) / np.sqrt(n - 1)
    if (np.ptp(x, axis=0) == 0).any() or (scale == 0).any():
        raise ValueError("Rank-deficient factor model: a factor is constant.")
    if not np.isfinite(scale).all():
        raise ValueError("Factor observations exceed supported numerical precision.")
    standardized = x_centered / scale
    u, singular, vt = np.linalg.svd(standardized, full_matrices=False)
    if singular[-1] <= np.finfo(float).eps * max(n, p) * singular[0]:
        raise ValueError("Rank-deficient factor model: factors are collinear.")
    condition = float(singular[0] / singular[-1])

    y_mean = y.mean(axis=0)
    y_centered = y - y_mean
    constant_assets = np.ptp(y, axis=0) == 0
    y_centered[:, constant_assets] = 0
    # Solving in standardized coordinates makes rank comparisons unit-neutral.
    # Express the resulting coefficients back in the caller's original units.
    fitted_standardized = vt.T @ ((u.T @ y_centered) / singular[:, None])
    betas = fitted_standardized / scale[:, None]
    intercepts = y_mean - x_mean @ betas
    residuals = y_centered - standardized @ fitted_standardized
    sse = (residuals ** 2).sum(axis=0)
    sst = (y_centered ** 2).sum(axis=0)
    residual_volatility = np.sqrt(sse / dof)

    inverse_root = vt.T / singular
    vif = (inverse_root ** 2).sum(axis=1) * (n - 1)
    beta_standard_errors = (
        np.linalg.norm(inverse_root, axis=1) / scale
    )[:, None] * residual_volatility
    intercept_standard_errors = np.sqrt(
        1 / n + np.linalg.norm((x_mean / scale) @ inverse_root) ** 2
    ) * residual_volatility
    covariance = x_centered.T @ x_centered / (n - 1)
    correlation = np.clip(standardized.T @ standardized / (n - 1), -1, 1)
    portfolio_betas = betas @ weights_series.to_numpy()
    finite_outputs = (betas, intercepts, residual_volatility, beta_standard_errors,
                      intercept_standard_errors, covariance, portfolio_betas, sst)
    if any(not np.isfinite(values).all() for values in finite_outputs):
        raise ValueError("Factor fit exceeds supported numerical precision.")

    asset_models = {}
    for i, ticker in enumerate(tickers):
        r_squared = float(1 - sse[i] / sst[i]) if sst[i] > 0 else None
        asset_models[ticker] = {
            "intercept": float(intercepts[i]),
            "betas": dict(zip(factors, betas[:, i].tolist(), strict=True)),
            "r_squared": r_squared,
            "adjusted_r_squared": None if r_squared is None else 1 - (1 - r_squared) * (n - 1) / dof,
            "residual_volatility": float(residual_volatility[i]),
            "coefficient_standard_errors": {
                "intercept": float(intercept_standard_errors[i]),
                "betas": dict(zip(factors, beta_standard_errors[:, i].tolist(), strict=True)),
            },
        }
    return {
        "estimation": {
            "start": sample.index[0].date().isoformat(),
            "end": sample.index[-1].date().isoformat(),
            "observations": n,
            "residual_degrees_of_freedom": dof,
        },
        "factor_units": {key: factor_units[key] for key in factors},
        "weights": weights_series.to_dict(),
        "asset_models": asset_models,
        "portfolio_betas": dict(zip(factors, portfolio_betas.tolist(), strict=True)),
        "factor_covariance": _matrix_records(covariance, factors),
        "factor_correlation": _matrix_records(correlation, factors),
        "factor_observed_ranges": {
            name: {"min": float(x[:, i].min()), "max": float(x[:, i].max())}
            for i, name in enumerate(factors)
        },
        "diagnostics": {
            "condition_number": condition,
            "rank": p + 1,
            "factor_rank": p,
            "design_columns": p + 1,
            "variance_inflation_factors": dict(zip(factors, vif.tolist(), strict=True)),
            "high_multicollinearity": bool(condition >= CONDITION_WARNING or (vif >= VIF_WARNING).any()),
        },
    }


def apply_factor_shock(model, shocks, *, initial_capital):
    """Compute reusable forward P&L from beta times simultaneous signed shocks."""
    if (isinstance(initial_capital, bool) or not isinstance(initial_capital, Real)
            or not math.isfinite(initial_capital) or initial_capital <= 0):
        raise ValueError("Initial capital must be finite and positive.")
    units = model["factor_units"]
    if not isinstance(shocks, Mapping) or set(shocks) - set(units):
        raise ValueError("Shocks must be a mapping of known factor names.")
    applied, flags = {}, []
    for factor, unit in units.items():
        shock = shocks.get(factor, {"value": 0.0, "unit": unit})
        if not isinstance(shock, Mapping) or set(shock) != {"value", "unit"} or shock["unit"] != unit:
            raise ValueError(f"Shock for {factor} must specify value and unit {unit}.")
        value = shock["value"]
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
            raise ValueError(f"Shock for {factor} must be a finite signed number.")
        applied[factor] = {"value": float(value), "unit": unit}
        observed = model["factor_observed_ranges"][factor]
        if value and not observed["min"] <= value <= observed["max"]:
            flags.append({"type": "factor_outside_estimation_range", "factor": factor})
        if unit == "decimal_return" and value < -1:
            flags.append({"type": "factor_loss_beyond_100_percent", "factor": factor})

    amounts = {factor: shock["value"] for factor, shock in applied.items()}
    asset_impacts = {
        ticker: math.fsum(betas["betas"][factor] * value for factor, value in amounts.items())
        for ticker, betas in model["asset_models"].items()
    }
    asset_pnl = {
        ticker: float(initial_capital * model["weights"][ticker] * impact)
        for ticker, impact in asset_impacts.items()
    }
    factor_impacts = {
        factor: model["portfolio_betas"][factor] * value for factor, value in amounts.items()
    }
    factor_pnl = {factor: float(initial_capital * impact) for factor, impact in factor_impacts.items()}
    impact = math.fsum(factor_impacts.values())
    pnl = float(initial_capital * impact)
    ending_value = float(initial_capital + pnl)
    amounts_to_check = [*asset_impacts.values(), *asset_pnl.values(), *factor_pnl.values(), pnl, ending_value]
    if not all(math.isfinite(value) for value in amounts_to_check):
        raise ValueError("Scenario amounts exceed supported numerical precision.")
    if any(not math.isclose(math.fsum(contributions.values()), pnl,
                            rel_tol=RECONCILIATION_RELATIVE_TOLERANCE,
                            abs_tol=initial_capital * RECONCILIATION_CAPITAL_TOLERANCE)
           for contributions in (asset_pnl, factor_pnl)):
        raise ValueError("Asset and factor P&L failed to reconcile.")
    for ticker, asset_impact in asset_impacts.items():
        if asset_impact < -1:
            flags.append({"type": "asset_loss_beyond_100_percent", "ticker": ticker})
    if ending_value <= 0:
        flags.append({"type": "nonpositive_ending_equity"})
    return {
        "shocks": applied,
        "asset_return_impacts": asset_impacts,
        "portfolio_return_impact": impact,
        "pnl": pnl,
        "factor_pnl": factor_pnl,
        "asset_pnl": asset_pnl,
        "ending_value": ending_value,
        "domain_flags": flags,
    }
