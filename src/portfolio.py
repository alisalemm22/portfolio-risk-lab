from collections.abc import Mapping

import numpy as np
import pandas as pd

def calculate_portfolio_returns(daily_returns, weights):
    """Calculate daily returns for a long-only portfolio rebalanced daily."""
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("Weights must be a nonempty mapping from ticker to weight.")
    ticker_weights = pd.Series(weights, dtype=float)
    if not np.isfinite(ticker_weights).all() or (ticker_weights < 0).any():
        raise ValueError("Weights must be finite and non-negative.")
    if not np.isclose(ticker_weights.sum(), 1.0, rtol=0, atol=1e-9):
        raise ValueError("Weights must sum to 1.")
    if not daily_returns.columns.is_unique:
        raise ValueError("Daily return ticker columns must be unique.")
    missing = ticker_weights.index.difference(daily_returns.columns)
    if len(missing):
        raise ValueError(f"Missing return data for tickers: {', '.join(missing)}")
    selected = daily_returns.loc[:, ticker_weights.index].astype(float)
    if len(selected) < 2:
        raise ValueError("At least two daily returns are required.")
    if not np.isfinite(selected).all().all():
        raise ValueError("Daily returns must be finite and contain no missing values.")
    if (selected < -1).any().any():
        raise ValueError("Daily returns cannot be below -100%.")
    return selected.dot(ticker_weights)

def calculate_metrics(portfolio_returns):
    """Return annualized volatility, Sharpe (None if undefined), and max drawdown."""
    returns = portfolio_returns.astype(float)
    if len(returns) < 2:
        raise ValueError("At least two portfolio returns are required to calculate metrics.")
    if not np.isfinite(returns).all():
        raise ValueError("Portfolio returns must be finite and contain no missing values.")
    if (returns < -1).any():
        raise ValueError("Portfolio returns cannot be below -100%.")

    volatility = 0.0 if returns.min() == returns.max() else returns.std() * np.sqrt(252)
    sharpe = returns.mean() * 252 / volatility if volatility > 0 else None
    wealth = (1 + returns).cumprod()
    # The starting investment is worth 1 before the first return.
    rolling_max = wealth.cummax().clip(lower=1.0)
    drawdown = wealth / rolling_max - 1
    max_drawdown = drawdown.min()
    return volatility, sharpe, max_drawdown

def calculate_cumulative(returns):
    return (1 + returns).cumprod() - 1
