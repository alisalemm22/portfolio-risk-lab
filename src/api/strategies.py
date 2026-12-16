"""Application requests and services for strategy and frozen holdout analysis."""

import hashlib
import hmac
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..backtest import DEFAULT_STARTING_CAPITAL, run_backtest
from ..portfolio import RISK_FREE_RATE, TRADING_DAYS_PER_YEAR
from ..reliability import parameter_grid, run_development, run_holdout
from ..research import read_snapshot
from ..research_inputs import read_config
from ..strategy import DEFAULT_LONG_WINDOW, DEFAULT_SHORT_WINDOW
from ..strategy_research import PRICE_BASIS, account_record, dated_records
from .ingestion import canonical_bytes, digest, frame, session_coverage
from .schemas import (
    Analysis,
    DailyTable,
    FiniteNumber,
    Identifier,
    PositiveCapital,
    SessionDate,
    StrictModel,
    TimeSeriesRequest,
)


MAX_FOLDS = 12
MAX_TRIALS = 128
MAX_COST_SCENARIOS = 4
MAX_WINDOW_CHOICES = 8
SessionWindow = Annotated[int, Field(strict=True, ge=1, le=1000)]
SessionCount = Annotated[int, Field(strict=True, ge=2, le=1000)]
BasisPoints = Annotated[FiniteNumber, Field(ge=0, lt=10_000)]
FreezeToken = Annotated[str, Field(pattern=r"^[0-9a-f]{64}\.[0-9a-f]{64}$")]


class ExecutionRequest(TimeSeriesRequest):
    prices: DailyTable = Field(description="Single-asset bars with exactly Open and Close columns.")
    ticker: Identifier
    price_basis: Literal["unadjusted_no_corporate_actions"] = Field(
        description="One price basis for signals, fills and valuation; corporate actions are unsupported.",
    )
    starting_capital: PositiveCapital = float(DEFAULT_STARTING_CAPITAL)
    fee_bps: BasisPoints = 0.0
    slippage_bps: BasisPoints = 0.0


class BacktestRequest(ExecutionRequest):
    short_window: SessionWindow = DEFAULT_SHORT_WINDOW
    long_window: SessionWindow = DEFAULT_LONG_WINDOW
    start: SessionDate | None = None
    end: SessionDate | None = None


class ExecutionCost(StrictModel):
    fee_bps: BasisPoints
    slippage_bps: BasisPoints


class DevelopmentRequest(ExecutionRequest):
    train_sessions: SessionCount
    evaluation_sessions: SessionCount
    holdout_sessions: SessionCount
    holdout_start: SessionDate
    holdout_end: SessionDate
    short_windows: Annotated[list[SessionWindow], Field(min_length=1, max_length=MAX_WINDOW_CHOICES)]
    long_windows: Annotated[list[SessionWindow], Field(min_length=1, max_length=MAX_WINDOW_CHOICES)]
    mode: Literal["rolling", "expanding"] = "rolling"
    objective: Literal["net_return", "sharpe_ratio"] = "net_return"
    cost_scenarios: Annotated[list[ExecutionCost], Field(max_length=MAX_COST_SCENARIOS)] = Field(
        default_factory=list,
    )


class HoldoutRequest(StrictModel):
    development: DevelopmentRequest
    freeze_token: FreezeToken
    holdout_prices: DailyTable

    @property
    def currency(self):
        return self.development.currency

    @property
    def provenance(self):
        return self.development.provenance


EXECUTION_ASSUMPTIONS = {
    "price_basis": PRICE_BASIS,
    "signal_time": "session_close",
    "execution_time": "next_available_open",
    "missing_open": "hold_position_and_use_latest_close_target",
    "position": "long_only_fractional_shares_or_cash",
    "final_position": "marked_at_final_close",
    "annual_risk_free_rate": RISK_FREE_RATE,
    "trading_days_per_year": TRADING_DAYS_PER_YEAR,
}
RELIABILITY_ASSUMPTIONS = EXECUTION_ASSUMPTIONS | {
    "account_start": "same_capital_in_cash_for_each_scored_window",
    "holdout_protocol": "authenticate_frozen_development_request_and_recompute_before_scoring_holdout",
}
EXECUTION_WARNING = "Corporate action and dividend accounting are unsupported; supply action-free price history."
HOLDOUT_WARNING = "The API checks the frozen inputs and holdout dates. Keep the holdout unseen until development is frozen."
STRATEGY_SOURCES = ("backtest.py", "portfolio.py", "strategy.py", "strategy_research.py", "api/strategies.py")
RELIABILITY_SOURCES = (*STRATEGY_SOURCES, "reliability.py")


def _prices(table):
    if set(table.columns) != {"Open", "Close"}:
        raise ValueError("Execution prices must have exactly the Open and Close columns.")
    return frame(table)


def _execution(request):
    return {key: getattr(request, key) for key in ("starting_capital", "fee_bps", "slippage_bps")}


def backtest(request):
    """Run the Phase 1A execution ledger and comparable benchmark."""
    bars = _prices(request.prices)
    coverage = session_coverage(bars.index, request.session_calendar, end=request.end)
    result = run_backtest(
        bars, short_window=request.short_window, long_window=request.long_window,
        start=request.start, end=request.end, **_execution(request),
    )
    dates = result.strategy.daily.index
    return Analysis(
        results={
            "evaluation": {
                "first_session": dates[0].date().isoformat(),
                "last_session": dates[-1].date().isoformat(),
                "observations": len(dates),
            },
            "signals": dated_records(result.signals),
            "strategy": account_record(result.strategy),
            "benchmark": account_record(result.benchmark),
        },
        assumptions=EXECUTION_ASSUMPTIONS,
        coverage=coverage,
        warnings=[EXECUTION_WARNING],
        sources=STRATEGY_SOURCES,
    )


def _reliability_execution(request):
    return _execution(request) | {
        "cost_scenarios": [scenario.model_dump(mode="json") for scenario in request.cost_scenarios],
    }


def _development(request):
    bars = _prices(request.prices)
    coverage = session_coverage(bars.index, request.session_calendar)
    last_session = bars.index[-1].date().isoformat()
    if not last_session < request.holdout_start < request.holdout_end:
        raise ValueError("Holdout start and end must be ordered after the development sample.")
    planned = None
    if request.session_calendar is not None:
        planned = [
            session for session in request.session_calendar
            if last_session < session <= request.holdout_end
        ]
        if (len(planned) != request.holdout_sessions or planned[0] != request.holdout_start
                or planned[-1] != request.holdout_end):
            raise ValueError("The expected calendar must include all pinned holdout sessions immediately after development.")
    grid = parameter_grid(request.short_windows, request.long_windows)
    warmup = max(long for _, long in grid)
    folds = max(0, len(bars) - warmup - request.train_sessions) // request.evaluation_sessions
    if folds > MAX_FOLDS or len(grid) * (folds + 1) > MAX_TRIALS:
        raise ValueError(f"Walk-forward analysis is limited to {MAX_FOLDS} folds and {MAX_TRIALS} total trials.")
    settings = {
        key: getattr(request, key)
        for key in ("train_sessions", "evaluation_sessions", "holdout_sessions",
                    "short_windows", "long_windows", "mode", "objective")
    }
    result = run_development(bars, **settings, **_reliability_execution(request))
    result["frozen"].update(
        holdout_start=request.holdout_start, holdout_end=request.holdout_end,
        planned_session_dates=planned,
    )
    return result, bars, coverage


def _freeze_signature(request, result_hash, signing_key):
    payload = canonical_bytes({
        "purpose": "strategy_holdout_freeze_v1",
        "development_request": request.model_dump(mode="json"),
        "development_result_sha256": result_hash,
    })
    return hmac.new(signing_key, payload, hashlib.sha256).hexdigest()


def development(request, signing_key):
    """Select parameters using development bars and issue a stateless freeze."""
    result, _, coverage = _development(request)
    result_hash = digest(result)
    token = f"{result_hash}.{_freeze_signature(request, result_hash, signing_key)}"
    return Analysis(
        results={**result, "freeze_token": token},
        assumptions=RELIABILITY_ASSUMPTIONS,
        coverage=coverage,
        warnings=[EXECUTION_WARNING, HOLDOUT_WARNING],
        sources=RELIABILITY_SOURCES,
    )


class InvalidHoldoutFreeze(ValueError):
    """A signed freeze failed verification for this development run."""


def holdout(request, signing_key):
    """Authenticate and reproduce the freeze before running holdout prices."""
    original = request.development
    expected_hash, signature = request.freeze_token.split(".")
    if not hmac.compare_digest(signature, _freeze_signature(original, expected_hash, signing_key)):
        raise InvalidHoldoutFreeze("Freeze token does not match the development request.")
    result, development_bars, development_coverage = _development(original)
    if not hmac.compare_digest(expected_hash, digest(result)):
        raise InvalidHoldoutFreeze("Freeze token does not match the reproduced development results.")

    held = _prices(request.holdout_prices)
    frozen = result["frozen"]
    dates = [session.date().isoformat() for session in held.index]
    if (len(dates) != frozen["holdout_sessions"] or dates[0] != frozen["holdout_start"]
            or dates[-1] != frozen["holdout_end"]):
        raise ValueError("Holdout prices must match the frozen start, end and session count.")
    planned = frozen["planned_session_dates"]
    if planned is not None and dates != planned:
        raise ValueError("Holdout dates do not match the frozen expected sessions.")
    coverage = session_coverage(
        development_bars.index[-1:].append(held.index), original.session_calendar,
    )
    outcome = run_holdout(development_bars, held, frozen, **_reliability_execution(original))
    return Analysis(
        results={"development_result_sha256": expected_hash, **outcome},
        assumptions=RELIABILITY_ASSUMPTIONS,
        coverage={"development": development_coverage, "holdout": coverage},
        warnings=[EXECUTION_WARNING, HOLDOUT_WARNING],
        sources=RELIABILITY_SOURCES,
    )


def _demo_prices(path):
    prices = read_snapshot(path.read_bytes()).astype(float)
    return {
        "dates": [day.date().isoformat() for day in prices.index],
        "columns": prices.astype(object).where(prices.notna(), None).to_dict(orient="list"),
    }


def strategy_demos(fixtures: Path):
    """Build demo bodies from fixed, bundled synthetic snapshots."""
    demos = []
    for slug, route, config_name, snapshot_name in (
        ("strategy-v1", "/strategy/backtest", "strategy_v1.json", "strategy_v1.csv"),
        ("reliability-v1", "/strategy/walk-forward/development",
         "reliability_v1.json", "reliability_v1_development.csv"),
    ):
        config = read_config(fixtures / config_name)
        config.pop("snapshot")
        demos.append((slug, route, config | {"prices": _demo_prices(fixtures / snapshot_name)}))
    return demos


def strategy_holdout_demo_prices(fixtures: Path):
    """Return holdout bars separately so the development body never contains them."""
    return _demo_prices(fixtures / "reliability_v1_holdout.csv")
