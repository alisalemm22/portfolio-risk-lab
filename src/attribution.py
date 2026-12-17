"""Estimate allocation, volatility attribution, and correlations as of a date."""

from collections.abc import Mapping
from itertools import combinations
from numbers import Integral, Real

import numpy as np
import pandas as pd

from .portfolio import TRADING_DAYS_PER_YEAR, align_portfolio_inputs
from .strategy import validate_sessions


RECONCILIATION_RELATIVE_TOLERANCE = 1e-10
RECONCILIATION_ABSOLUTE_TOLERANCE = 1e-12
ZERO_VOLATILITY_RELATIVE_TOLERANCE = 32 * np.finfo(float).eps


def _window_size(value, name):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 2:
        raise ValueError(f"{name} must be an integer of at least two returns.")


def _moments(returns, weights):
    """Use one complete, jointly observed sample for all entries."""
    count = len(returns) - 1
    centered = returns - returns.mean(axis=0)
    # A constant column has zero variance even if its floating-point mean rounded.
    centered[:, np.ptp(returns, axis=0) == 0] = 0
    covariance = centered.T @ centered / count
    deviations = np.sqrt(covariance.diagonal())
    scale = np.outer(deviations, deviations)
    correlation = np.full_like(covariance, np.nan)
    np.divide(covariance, scale, out=correlation, where=scale > 0)
    correlation = np.clip(correlation, -1, 1)

    centered_portfolio = centered @ weights
    daily_volatility = np.linalg.norm(centered_portfolio) / np.sqrt(count)
    numerical_floor = ZERO_VOLATILITY_RELATIVE_TOLERANCE * (weights @ deviations)
    if daily_volatility <= numerical_floor:
        daily_volatility = 0.0
    if not np.isfinite(covariance).all() or not np.isfinite(daily_volatility):
        raise ValueError("Returns exceed supported numerical precision.")
    return covariance, correlation, daily_volatility, centered, centered_portfolio


def _pairs(correlation, tickers):
    return [
        {"left": tickers[i], "right": tickers[j],
         "correlation": float(correlation[i, j]) if np.isfinite(correlation[i, j]) else None}
        for i, j in combinations(range(len(tickers)), 2)
    ]


def _matrix_records(matrix, tickers):
    return {
        row: {col: float(value) if np.isfinite(value) else None
              for col, value in zip(tickers, values, strict=True)}
        for row, values in zip(tickers, matrix, strict=True)
    }


def analyze_risk(
    returns, weights, *, as_of, estimation_window, rolling_window, correlation_threshold=0.8,
):
    """Analyze long-only constant weights on aligned daily returns through as_of."""
    _window_size(estimation_window, "Estimation window")
    _window_size(rolling_window, "Rolling window")
    if (isinstance(correlation_threshold, bool) or not isinstance(correlation_threshold, Real)
            or not 0 <= correlation_threshold <= 1):
        raise ValueError("Correlation threshold must be between 0 and 1.")
    if not isinstance(returns, pd.DataFrame) or not returns.columns.is_unique:
        raise ValueError("Provide a return table with unique ticker columns.")
    if not isinstance(weights, Mapping) or set(returns.columns) != set(weights):
        raise ValueError("Return ticker columns must match the portfolio weight keys exactly.")
    validate_sessions(returns.index)
    if as_of is None:
        raise ValueError("An explicit as-of session date is required.")
    cutoff = pd.Timestamp(as_of)
    validate_sessions(pd.DatetimeIndex([cutoff]))
    available = returns.loc[:cutoff]
    if len(available) < max(estimation_window, rolling_window):
        raise ValueError("Insufficient return history through the as-of date for the requested windows.")

    # Convert only observed data. An invalid future value can change a column's
    # inferred dtype without changing the historical observations.
    # Use canonical ticker ordering for both the matrix and portfolio weights.
    if any(not isinstance(ticker, str) for ticker in weights):
        raise ValueError("Weight keys must be nonempty ticker symbols.")
    tickers = sorted(weights)
    selected, ticker_weights = align_portfolio_inputs(
        available.apply(pd.to_numeric), {ticker: weights[ticker] for ticker in tickers},
    )
    assets = selected.to_numpy()
    vector = ticker_weights.to_numpy()
    annualizer = np.sqrt(TRADING_DAYS_PER_YEAR)

    sample = assets[-estimation_window:]
    covariance, correlation, volatility, centered, centered_portfolio = _moments(sample, vector)
    annual_volatility = volatility * annualizer
    contributions = []
    if volatility:
        # Equivalent to sqrt(252) * (covariance @ weights) / daily volatility.
        # Cross-products with centered portfolio returns avoid subtracting
        # nearly cancelling entries of the covariance matrix.
        direction = centered_portfolio / (volatility * np.sqrt(estimation_window - 1))
        marginal = (centered.T @ direction) * (annualizer / np.sqrt(estimation_window - 1))
        component = vector * marginal
        if not np.isclose(component.sum(), annual_volatility,
                          rtol=RECONCILIATION_RELATIVE_TOLERANCE,
                          atol=RECONCILIATION_ABSOLUTE_TOLERANCE):
            raise ValueError("Component volatility failed to reconcile to portfolio volatility.")
    for i, ticker in enumerate(tickers):
        contributions.append({
            "ticker": ticker,
            "weight": float(vector[i]),
            "marginal_volatility": float(marginal[i]) if volatility else None,
            "component_volatility": float(component[i]) if volatility else None,
            "percentage_contribution": float(component[i] / annual_volatility) if volatility else None,
        })

    pairs = _pairs(correlation, tickers)
    rolling = []
    for stop in range(rolling_window, len(available) + 1):
        start = stop - rolling_window
        _, corr, vol, _, _ = _moments(assets[start:stop], vector)
        rolling.append({
            "start": available.index[start].date().isoformat(),
            "end": available.index[stop - 1].date().isoformat(),
            "annualized_portfolio_volatility": float(vol * annualizer),
            "pairwise_correlations": _pairs(corr, tickers),
        })
    hhi = vector @ vector
    return {
        "estimation": {
            "start": available.index[-estimation_window].date().isoformat(),
            "end": available.index[-1].date().isoformat(),
            "observations": estimation_window,
        },
        "annualized_portfolio_volatility": float(annual_volatility),
        "covariance": _matrix_records(covariance, tickers),
        "correlation": _matrix_records(correlation, tickers),
        "contributions": contributions,
        "concentration": {
            "largest_weight": float(vector.max()),
            "top_three_weight": float(np.sort(vector)[-3:].sum()),
            "hhi": float(hhi),
            "effective_holdings": float(1 / hhi),
        },
        "pairwise_correlations": pairs,
        "highly_correlated_pairs": [
            pair for pair in pairs if pair["correlation"] is not None and pair["correlation"] >= 0
            and (pair["correlation"] >= correlation_threshold
                 or abs(pair["correlation"] - correlation_threshold) <= 1e-12)
        ],
        "rolling": rolling,
    }
