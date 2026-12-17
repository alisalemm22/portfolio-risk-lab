"""Single-asset long-or-cash simulation using close signals and next-open fills."""

from dataclasses import dataclass
import math
from numbers import Real

import pandas as pd

from .portfolio import calculate_metrics
from .strategy import (
    DEFAULT_LONG_WINDOW,
    DEFAULT_SHORT_WINDOW,
    moving_average_signals,
    validate_prices,
    validate_sessions,
)

DEFAULT_STARTING_CAPITAL = 10_000


@dataclass
class AccountResult:
    daily: pd.DataFrame
    trades: pd.DataFrame
    metrics: dict


@dataclass
class BacktestComparison:
    signals: pd.DataFrame
    strategy: AccountResult
    benchmark: AccountResult


def simulate_execution(bars, prior_targets, signal_dates, *, capital, fee_rate, slippage_rate):
    """Fill the preceding close's target at the current open if available."""
    cash, shares = float(capital), 0.0
    trades, daily = [], []
    turnover = 0.0
    for bar, target, signal_date in zip(bars.itertuples(), prior_targets, signal_dates, strict=True):
        is_long = shares > 0
        if pd.notna(bar.Open) and bool(target) != is_long:
            open_equity = cash + shares * bar.Open
            if target:
                side = "buy"
                fill = bar.Open * (1 + slippage_rate)
                notional = cash / (1 + fee_rate)
                quantity = notional / fill
                cash, shares = 0.0, quantity
            else:
                side = "sell"
                fill = bar.Open * (1 - slippage_rate)
                quantity = shares
                notional = quantity * fill
                cash, shares = cash + notional * (1 - fee_rate), 0.0

            if not math.isfinite(quantity) or quantity <= 0 or not math.isfinite(open_equity):
                raise ValueError("Capital and opening prices exceed supported numeric precision.")
            fee = notional * fee_rate
            slippage = quantity * abs(fill - bar.Open)
            turnover += quantity * bar.Open / open_equity
            trades.append((signal_date, bar.Index, side, bar.Open, fill, quantity, fee, slippage))

        equity = cash + shares * bar.Close
        if not math.isfinite(equity) or equity <= 0:
            raise ValueError("Simulated equity must remain finite and positive.")
        daily.append((cash, shares, equity))

    ledger = pd.DataFrame(trades, columns=[
        "signal_date", "execution_date", "side", "open_price", "fill_price",
        "shares", "fee", "slippage_cost",
    ])
    equity_path = pd.DataFrame(daily, index=bars.index, columns=["cash", "shares", "equity"])
    return equity_path, ledger, turnover


def _evaluate(bars, targets, signal_dates, *, capital, fee_rate, slippage_rate):
    daily, trades, turnover = simulate_execution(
        bars, targets, signal_dates, capital=capital, fee_rate=fee_rate, slippage_rate=slippage_rate,
    )
    gross_daily = daily
    if fee_rate or slippage_rate:
        gross_daily, _, _ = simulate_execution(
            bars, targets, signal_dates, capital=capital, fee_rate=0, slippage_rate=0,
        )
    equity = daily["equity"]
    returns = equity / equity.shift(fill_value=capital) - 1
    volatility, sharpe, drawdown = calculate_metrics(returns)
    return AccountResult(daily, trades, {
        "gross_return": float(gross_daily["equity"].iloc[-1] / capital - 1),
        "net_return": float(equity.iloc[-1] / capital - 1),
        "max_drawdown": float(drawdown),
        "annualized_volatility": float(volatility),
        "sharpe_ratio": None if sharpe is None else float(sharpe),
        "turnover": turnover,
        "trade_count": len(trades),
        "total_trading_costs": float(trades["fee"].sum() + trades["slippage_cost"].sum()),
    })


def run_backtest(
    bars, *, short_window=DEFAULT_SHORT_WINDOW, long_window=DEFAULT_LONG_WINDOW,
    starting_capital=DEFAULT_STARTING_CAPITAL,
    fee_bps=0, slippage_bps=0, start=None, end=None,
):
    """Compare a price crossover with buy-and-hold on the same single-asset bars."""
    for label, value in (("Starting capital", starting_capital), ("Fee bps", fee_bps),
                         ("Slippage bps", slippage_bps)):
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
            raise ValueError(f"{label} must be a finite real number.")
    if starting_capital <= 0:
        raise ValueError("Starting capital must be positive.")
    if not 0 <= fee_bps < 10_000 or not 0 <= slippage_bps < 10_000:
        raise ValueError("Fee and slippage bps must be between 0 and 10,000 (exclusive upper bound).")
    if not isinstance(bars, pd.DataFrame) or not bars.columns.is_unique or not {"Open", "Close"} <= set(bars):
        raise ValueError("Provide a table with unique Open and Close columns.")
    index = bars.index
    validate_sessions(index)
    for date in (start, end):
        if date is not None:
            validate_sessions(pd.DatetimeIndex([pd.Timestamp(date)]))
    if end is not None and (index.empty or pd.Timestamp(end) > index[-1]):
        raise ValueError("Price history must cover the requested end date.")
    stop = len(index) if end is None else index.searchsorted(pd.Timestamp(end), side="right")
    close = bars["Close"].iloc[:stop]
    signals = moving_average_signals(close, short_window=short_window, long_window=long_window)
    first = long_window if start is None else index.searchsorted(pd.Timestamp(start))
    if first < long_window or stop < long_window + 2:
        raise ValueError("Insufficient history for moving-average warm-up and at least two evaluation sessions.")
    if stop - first < 2:
        raise ValueError("At least two evaluation sessions are required.")

    scored = bars.iloc[first:stop][["Open", "Close"]].copy()
    scored["Open"] = validate_prices(scored["Open"], label="Open", allow_missing=True)
    scored["Close"] = validate_prices(scored["Close"], label="Close")
    previous_closes = signals.index[first - 1:stop - 1]
    targets = signals.loc[previous_closes, "target"]
    if targets.isna().any():
        raise ValueError("Unable to calculate a moving average for the evaluation window.")
    assumptions = {"capital": starting_capital, "fee_rate": fee_bps / 10_000,
                   "slippage_rate": slippage_bps / 10_000}
    strategy = _evaluate(scored, targets, previous_closes, **assumptions)
    benchmark = _evaluate(scored, [1] * len(scored), [previous_closes[0]] * len(scored), **assumptions)
    return BacktestComparison(signals, strategy, benchmark)
