"""Replay fixed portfolio exposures through dated adjusted-close scenarios."""

from collections.abc import Mapping
from datetime import date
from numbers import Real

import numpy as np
import pandas as pd

from .data import get_daily_returns
from .portfolio import align_portfolio_inputs
from .strategy import validate_sessions


POLICIES = ("buy_and_hold", "daily_rebalanced")
PNL_RELATIVE_TOLERANCE = 1e-10
RECOVERY_RELATIVE_TOLERANCE = 1e-12


def _session(value, label):
    if not isinstance(value, (str, date, np.datetime64)):
        raise ValueError(f"{label} must be an explicit session date.")
    timestamp = pd.Timestamp(value)
    validate_sessions(pd.DatetimeIndex([timestamp]))
    return timestamp


def _drawdown(equity, dates):
    previous_peaks = np.maximum.accumulate(equity)
    drawdowns = equity / previous_peaks - 1
    drawdowns[drawdowns >= -RECOVERY_RELATIVE_TOLERANCE] = 0
    trough = int(drawdowns.argmin())
    details = {
        "max_drawdown": float(drawdowns[trough]),
        "peak_date": None,
        "trough_date": None,
        "recovery_date": None,
        "recovery_status": "no_drawdown",
        "peak_to_recovery_sessions": None,
        "trough_to_recovery_sessions": None,
    }
    if drawdowns[trough] < 0:
        peak_value = previous_peaks[trough]
        peak = int(np.flatnonzero(equity[:trough] == peak_value)[-1])
        details.update(
            peak_date=dates[peak], trough_date=dates[trough], recovery_status="unrecovered",
        )
        recovered = np.flatnonzero(equity[trough + 1:] >= peak_value * (1 - RECOVERY_RELATIVE_TOLERANCE))
        if len(recovered):
            recovery = trough + 1 + int(recovered[0])
            details.update(
                recovery_date=dates[recovery], recovery_status="recovered",
                peak_to_recovery_sessions=recovery - peak, trough_to_recovery_sessions=recovery - trough,
            )
    return drawdowns, details


def _account(returns, ticker_weights, capital, policy, dates):
    weights = ticker_weights.to_numpy()
    weights = weights / weights.sum()
    asset_returns = returns.to_numpy()
    if policy == "buy_and_hold":
        initial_values = capital * weights
        holdings = initial_values * np.cumprod(1 + asset_returns, axis=0)
        closing_equity = holdings.sum(axis=1) / initial_values.sum() * capital
        asset_pnl = holdings[-1] - initial_values
        ending_values = holdings[-1]
    else:
        closing_equity = capital * np.cumprod(1 + asset_returns @ weights)
        beginning_equity = np.r_[capital, closing_equity[:-1]]
        beginning_holdings = beginning_equity[:, None] * weights
        changes = beginning_holdings * asset_returns
        asset_pnl = changes.sum(axis=0)
        ending_values = beginning_holdings[-1] + changes[-1]

    equity = np.r_[capital, closing_equity]
    if not np.isfinite(equity).all() or (equity <= 0).any():
        raise ValueError("Scenario wealth exceeds supported numerical precision.")
    pnl = equity[-1] - capital
    if not np.isclose(asset_pnl.sum(), pnl, atol=capital * PNL_RELATIVE_TOLERANCE,
                      rtol=PNL_RELATIVE_TOLERANCE):
        raise ValueError("Asset P&L did not reconcile to portfolio P&L.")

    drawdowns, details = _drawdown(equity, dates)
    daily_returns = equity[1:] / equity[:-1] - 1
    worst = int(daily_returns.argmin())
    by_ticker = {ticker: float(value) for ticker, value in zip(ticker_weights.index, asset_pnl, strict=True)}
    losses = sorted((value, ticker) for ticker, value in by_ticker.items() if value < 0)
    return {
        "starting_value": float(capital),
        "ending_value": float(equity[-1]),
        "cumulative_return": float(equity[-1] / capital - 1),
        "pnl": float(pnl),
        "worst_daily_return": float(daily_returns[worst]),
        "worst_daily_return_date": dates[worst + 1],
        **details,
        "asset_pnl": by_ticker,
        "largest_loss_contributors": [{"ticker": ticker, "pnl": value} for value, ticker in losses],
        "ending_weights": dict(zip(
            ticker_weights.index, (ending_values / ending_values.sum()).tolist(), strict=True,
        )),
        "daily": [
            {"date": date, "equity": float(value), "daily_return": float(daily_returns[i - 1]) if i else None,
             "drawdown": float(drawdowns[i])}
            for i, (date, value) in enumerate(zip(dates, equity, strict=True))
        ],
    }


def replay_scenario(prices, weights, *, initial_capital, exposure_as_of, start, end, policy, benchmark=None):
    """Apply declared exposures retrospectively. Start and end are scored sessions."""
    if (isinstance(initial_capital, bool) or not isinstance(initial_capital, Real)
            or not np.isfinite(initial_capital) or initial_capital <= 0):
        raise ValueError("Initial capital must be a finite positive number.")
    if policy not in POLICIES:
        raise ValueError("Portfolio policy must be buy_and_hold or daily_rebalanced.")
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("Weights must be a nonempty mapping from ticker to weight.")
    if any(not isinstance(ticker, str) or not ticker.strip() for ticker in weights):
        raise ValueError("Weight keys must be nonempty ticker symbols.")
    if benchmark is not None and (not isinstance(benchmark, str) or not benchmark.strip()):
        raise ValueError("Benchmark must be a ticker symbol.")
    if not isinstance(prices, pd.DataFrame) or not prices.columns.is_unique:
        raise ValueError("Provide a price table with unique ticker columns.")

    exposure_date = _session(exposure_as_of, "Exposure as-of date")
    start, end = _session(start, "Scenario start"), _session(end, "Scenario end")
    validate_sessions(prices.index)
    if start > end:
        raise ValueError("Scenario start must be on or before the end.")
    if start not in prices.index or end not in prices.index:
        raise ValueError("Scenario start and end must both have a price observation.")
    first, last = prices.index.get_loc(start), prices.index.get_loc(end)
    if first == 0:
        raise ValueError("A price observation before the first scored return is required.")
    tickers = sorted(set(weights) | ({benchmark} if benchmark else set()))
    missing = [ticker for ticker in tickers if ticker not in prices]
    if missing:
        raise ValueError(f"Missing price coverage for tickers: {', '.join(missing)}.")
    window = prices.iloc[first - 1:last + 1][tickers]
    invalid = window.columns[window.isna().any()].tolist()
    if invalid:
        raise ValueError(f"Missing price observations in scenario for tickers: {', '.join(invalid)}.")
    daily = get_daily_returns(window)
    selected, aligned_weights = align_portfolio_inputs(
        daily, {ticker: weights[ticker] for ticker in sorted(weights)}, min_observations=1,
    )
    dates = [date.date().isoformat() for date in window.index]
    capital = float(initial_capital)
    return {
        "exposure_as_of": exposure_date.date().isoformat(),
        "initial_price_date": dates[0],
        "first_return_date": dates[1],
        "last_return_date": dates[-1],
        "observations": len(daily),
        "policy": policy,
        "portfolio": _account(selected, aligned_weights, capital, policy, dates),
        "benchmark": _account(daily[[benchmark]], pd.Series({benchmark: 1.0}), capital, "buy_and_hold", dates)
        if benchmark is not None else None,
    }
