"""Application adapters for portfolio, attribution, and historical stress engines."""

import math
from pathlib import Path
from typing import Annotated, Literal

import pandas as pd
from pydantic import Field, StringConstraints, model_validator

from ..attribution import (
    RECONCILIATION_ABSOLUTE_TOLERANCE,
    RECONCILIATION_RELATIVE_TOLERANCE,
    ZERO_VOLATILITY_RELATIVE_TOLERANCE,
    analyze_risk,
)
from ..data import PRICE_ADJUSTMENT_POLICY, get_daily_returns
from ..portfolio import (
    RISK_FREE_RATE,
    TRADING_DAYS_PER_YEAR,
    calculate_cumulative,
    calculate_metrics,
    calculate_portfolio_returns,
)
from ..research import read_snapshot
from ..research_inputs import read_config
from ..stress import POLICIES, PNL_RELATIVE_TOLERANCE, RECOVERY_RELATIVE_TOLERANCE, replay_scenario
from .ingestion import frame, session_coverage
from .schemas import (
    Analysis,
    DailyTable,
    FiniteNumber,
    Identifier,
    PositiveCapital,
    SessionDate,
    StrictModel,
    TimeSeriesRequest,
    Weights,
)


MAX_ROLLING_PAIR_RECORDS = 50_000
MAX_STRESS_SESSIONS_ACROSS_RUNS = 4_000
Window = Annotated[int, Field(ge=2, le=1000)]
ScenarioPolicy = Literal["buy_and_hold", "daily_rebalanced"]


class AdjustedCloseRequest(TimeSeriesRequest):
    prices: DailyTable
    weights: Weights
    price_adjustment: Literal["split_and_dividend_adjusted_close"] = PRICE_ADJUSTMENT_POLICY


class PortfolioRequest(AdjustedCloseRequest):
    start: SessionDate
    end: SessionDate

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.start > self.end:
            raise ValueError("Evaluation start must be on or before the end.")
        return self


class AttributionRequest(AdjustedCloseRequest):
    as_of: SessionDate
    estimation_window: Window
    rolling_window: Window
    correlation_threshold: Annotated[FiniteNumber, Field(ge=0, le=1)] = 0.8


class HistoricalScenario(StrictModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    start: SessionDate
    end: SessionDate

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.start > self.end:
            raise ValueError("Scenario start must be on or before its end.")
        return self


class HistoricalStressRequest(AdjustedCloseRequest):
    initial_capital: PositiveCapital
    exposure_as_of: SessionDate
    scenarios: Annotated[list[HistoricalScenario], Field(min_length=1, max_length=8)]
    policies: Annotated[list[ScenarioPolicy], Field(min_length=1, max_length=2)] = Field(
        default_factory=lambda: list(POLICIES),
    )
    benchmark: Identifier | None = None

    @model_validator(mode="after")
    def unique_scenarios_and_policies(self):
        if len({scenario.name for scenario in self.scenarios}) != len(self.scenarios):
            raise ValueError("Scenario names must be unique.")
        if len(set(self.policies)) != len(self.policies):
            raise ValueError("Historical stress policies must be unique.")
        return self


def _calendar_warning(coverage):
    if coverage["status"] == "unverified":
        return ["Session coverage is unverified without an expected trading calendar."]
    return []


def portfolio(request: PortfolioRequest) -> Analysis:
    """Evaluate a long-only portfolio with daily target weights."""
    prices = frame(request.prices)
    returns = get_daily_returns(prices)
    start, end = pd.Timestamp(request.start), pd.Timestamp(request.end)
    if start <= prices.index[0] or end > prices.index[-1]:
        raise ValueError("Snapshot must include a closing price before start and cover the end date.")
    prior = prices.index[prices.index.searchsorted(start) - 1]
    coverage = session_coverage(prices.loc[prior:end].index, request.session_calendar, end=end)
    daily = calculate_portfolio_returns(returns.loc[start:end], request.weights)
    volatility, sharpe, drawdown = calculate_metrics(daily)
    cumulative = calculate_cumulative(daily)
    if not all(math.isfinite(value) for value in (volatility, drawdown, cumulative.iloc[-1])) or (
        sharpe is not None and not math.isfinite(sharpe)
    ):
        raise ValueError("Portfolio results exceed supported numerical precision.")
    return Analysis(
        results={
            "daily_returns": {day.date().isoformat(): float(value) for day, value in daily.items()},
            "cumulative_returns": {prior.date().isoformat(): 0.0} | {
                day.date().isoformat(): float(value) for day, value in cumulative.items()
            },
            "cumulative_return": float(cumulative.iloc[-1]),
            "annualized_volatility": float(volatility),
            "sharpe_ratio": None if sharpe is None else float(sharpe),
            "max_drawdown": float(drawdown),
        },
        assumptions={
            "return_convention": "daily_close_to_close_simple",
            "rebalancing": "daily_to_target_weights",
            "long_only": True,
            "transaction_costs": 0,
            "annual_risk_free_rate": RISK_FREE_RATE,
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
            "price_adjustment": request.price_adjustment,
            "currency_conversion": False,
        },
        coverage={
            "sessions": coverage,
            "evaluation": {
                "first_return_date": daily.index[0].date().isoformat(),
                "last_return_date": daily.index[-1].date().isoformat(),
                "observations": len(daily),
            },
        },
        warnings=_calendar_warning(coverage),
        sources=("api/market.py", "data.py", "portfolio.py", "research_inputs.py", "strategy.py"),
    )


def attribution(request: AttributionRequest) -> Analysis:
    """Attribute annualized volatility as of a supplied observation cutoff."""
    prices = frame(request.prices)
    if set(prices.columns) != set(request.weights):
        raise ValueError("Attribution prices must match the portfolio weight keys exactly.")
    cutoff = pd.Timestamp(request.as_of)
    observed = prices.loc[:cutoff]
    returns = get_daily_returns(observed)
    pairs = len(prices.columns) * (len(prices.columns) - 1) // 2
    windows = max(0, len(returns) - request.rolling_window + 1)
    if pairs * windows > MAX_ROLLING_PAIR_RECORDS:
        raise ValueError("Attribution exceeds the rolling correlation workload limit.")
    coverage = session_coverage(observed.index, request.session_calendar, end=cutoff)
    result = analyze_risk(
        returns, request.weights, as_of=cutoff, estimation_window=request.estimation_window,
        rolling_window=request.rolling_window, correlation_threshold=request.correlation_threshold,
    )
    return Analysis(
        results=result,
        assumptions={
            "return_convention": "daily_close_to_close_simple",
            "covariance_convention": "daily_sample_covariance",
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
            "portfolio": "long_only_fully_invested_fixed_target_weights",
            "price_adjustment": request.price_adjustment,
            "currency_conversion": False,
            "reconciliation_absolute_tolerance": RECONCILIATION_ABSOLUTE_TOLERANCE,
            "reconciliation_relative_tolerance": RECONCILIATION_RELATIVE_TOLERANCE,
            "zero_volatility_relative_tolerance": float(ZERO_VOLATILITY_RELATIVE_TOLERANCE),
        },
        coverage={"sessions": coverage, "estimation": result["estimation"]},
        warnings=_calendar_warning(coverage),
        sources=("api/market.py", "attribution.py", "data.py", "portfolio.py", "research_inputs.py", "strategy.py"),
    )


def historical_stress(request: HistoricalStressRequest) -> Analysis:
    """Replay fixed weights over user-supplied dated market scenarios."""
    prices = frame(request.prices)
    work = sum(len(prices.loc[scenario.start:scenario.end]) for scenario in request.scenarios)
    if work * len(request.policies) > MAX_STRESS_SESSIONS_ACROSS_RUNS:
        raise ValueError("Historical stress exceeds the combined scenario session limit.")
    scenarios, coverages = [], {}
    for scenario in request.scenarios:
        runs = [
            replay_scenario(
                prices, request.weights, initial_capital=request.initial_capital,
                exposure_as_of=request.exposure_as_of, start=scenario.start, end=scenario.end,
                policy=policy, benchmark=request.benchmark,
            )
            for policy in request.policies
        ]
        initial = runs[0]["initial_price_date"]
        coverage = session_coverage(prices.loc[initial:scenario.end].index, request.session_calendar)
        coverages[scenario.name] = coverage
        scenarios.append(scenario.model_dump() | {"session_coverage": coverage, "runs": runs})
    warnings = ["Scenarios replay the declared exposures retrospectively."]
    if any(report["status"] == "unverified" for report in coverages.values()):
        warnings.extend(_calendar_warning({"status": "unverified"}))
    return Analysis(
        results={"scenarios": scenarios},
        assumptions={
            "interpretation": "apply_declared_exposures_to_historical_returns",
            "return_convention": "daily_close_to_close_simple",
            "portfolio": "long_only_fully_invested",
            "fractional_holdings": True,
            "price_adjustment": request.price_adjustment,
            "currency_conversion": False,
            "transaction_costs": 0,
            "taxes": 0,
            "dividends": "embedded_in_adjusted_close_proxy",
            "ending_weights": "marked_before_next_rebalance",
            "recovery_scope": "within_each_scenario_including_baseline",
            "recovery_duration_units": "observed_sessions",
            "pnl_relative_tolerance": PNL_RELATIVE_TOLERANCE,
            "recovery_relative_tolerance": RECOVERY_RELATIVE_TOLERANCE,
        },
        coverage={"scenarios": coverages},
        warnings=warnings,
        sources=("api/market.py", "data.py", "portfolio.py", "research_inputs.py", "strategy.py", "stress.py"),
    )


def market_demos(fixtures: Path) -> list[tuple[str, str, dict]]:
    """Load only known, bundled fixtures into example request bodies."""
    demos = []
    for slug, route, basename in (
        ("portfolio", "/portfolio", "portfolio_v1"),
        ("portfolio-lab", "/portfolio", "dashboard_portfolio_v1"),
        ("attribution", "/risk/attribution", "attribution_v1"),
        ("historical-stress", "/stress/historical", "stress_v1"),
    ):
        config = read_config(fixtures / f"{basename}.json")
        config.pop("snapshot")
        # The server marks the catalog fixtures as synthetic in its own envelope.
        config.pop("provenance", None)
        data = read_snapshot((fixtures / f"{basename}.csv").read_bytes()).astype(float)
        dates = [day.date().isoformat() for day in data.index]
        request = config | {
            "prices": {"dates": dates, "columns": data.to_dict(orient="list")},
            "session_calendar": dates,
        }
        demos.append((slug, route, request))
    return demos
