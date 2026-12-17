from collections.abc import Mapping

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
RISK_FREE_RATE = 0.0


def align_portfolio_inputs(daily_returns, weights, *, min_observations=2):
    """Validate long-only weights and return a matched asset table and weight Series."""
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("Weights must be a nonempty mapping from ticker to weight.")
    if any(not isinstance(ticker, str) or not ticker.strip() for ticker in weights):
        raise ValueError("Weight keys must be nonempty ticker symbols.")
    if any(isinstance(weight, (bool, np.bool_)) or np.iscomplexobj(weight)
           for weight in weights.values()):
        raise ValueError("Weights must be real numeric fractions.")
    ticker_weights = pd.Series(dict(weights), dtype=float)
    if not np.isfinite(ticker_weights).all() or (ticker_weights < 0).any():
        raise ValueError("Weights must be finite and non-negative.")
    if not np.isclose(ticker_weights.sum(), 1.0, rtol=0, atol=1e-9):
        raise ValueError("Weights must sum to 1.")
    if not daily_returns.columns.is_unique:
        raise ValueError("Daily return ticker columns must be unique.")
    index = daily_returns.index
    if index.hasnans or not index.is_unique or not index.is_monotonic_increasing:
        raise ValueError("Daily return timestamps must be present, unique, and sorted ascending.")
    missing = ticker_weights.index.difference(daily_returns.columns)
    if len(missing):
        raise ValueError(f"Missing return data for tickers: {', '.join(missing)}")
    selected = daily_returns.loc[:, ticker_weights.index]
    if np.iscomplexobj(selected.to_numpy()):
        raise ValueError("Daily returns must be real numbers.")
    selected = selected.astype(float)
    if len(selected) < min_observations:
        message = "At least two daily returns are required." if min_observations == 2 else (
            f"At least {min_observations} daily return observations are required."
        )
        raise ValueError(message)
    if not np.isfinite(selected).all().all():
        raise ValueError("Daily returns must be finite and contain no missing values.")
    if (selected < -1).any().any():
        raise ValueError("Daily returns cannot be below -100%.")
    return selected, ticker_weights


def calculate_portfolio_returns(daily_returns, weights):
    """Calculate daily returns for a long-only portfolio rebalanced daily."""
    selected, ticker_weights = align_portfolio_inputs(daily_returns, weights)
    return selected.dot(ticker_weights)


def _wealth_path(returns):
    with np.errstate(over="ignore", invalid="ignore"):
        wealth = (1 + returns).cumprod()
    if not np.isfinite(wealth.to_numpy()).all():
        raise ValueError("Compounded wealth exceeds supported numerical precision.")
    return wealth


def calculate_metrics(portfolio_returns):
    """Return annualized volatility, zero-rate Sharpe, and signed max drawdown."""
    index = portfolio_returns.index
    if index.hasnans or not index.is_unique or not index.is_monotonic_increasing:
        raise ValueError("Portfolio return timestamps must be present, unique, and sorted ascending.")
    if np.iscomplexobj(portfolio_returns.to_numpy()):
        raise ValueError("Portfolio returns must be real numbers.")
    returns = portfolio_returns.astype(float)
    if len(returns) < 2:
        raise ValueError("At least two portfolio returns are required to calculate metrics.")
    if not np.isfinite(returns).all():
        raise ValueError("Portfolio returns must be finite and contain no missing values.")
    if (returns < -1).any():
        raise ValueError("Portfolio returns cannot be below -100%.")

    wealth = _wealth_path(returns)
    with np.errstate(over="ignore", invalid="ignore"):
        daily_volatility = 0.0 if returns.min() == returns.max() else returns.std()
        volatility = daily_volatility * np.sqrt(TRADING_DAYS_PER_YEAR)
        sharpe = ((returns.mean() * TRADING_DAYS_PER_YEAR - RISK_FREE_RATE) / volatility
                  if volatility > 0 else None)
    if not np.isfinite(volatility) or (sharpe is not None and not np.isfinite(sharpe)):
        raise ValueError("Portfolio risk metrics exceed supported numerical precision.")
    # The starting investment is worth 1 before the first return.
    rolling_max = wealth.cummax().clip(lower=1.0)
    drawdown = wealth / rolling_max - 1
    max_drawdown = drawdown.min()
    return volatility, sharpe, max_drawdown


def calculate_cumulative(returns):
    return _wealth_path(returns) - 1
