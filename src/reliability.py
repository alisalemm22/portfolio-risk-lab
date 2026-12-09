"""Chronological parameter selection and independent out-of-sample accounts."""

from collections import Counter
from itertools import product
import math
from numbers import Integral, Real
from statistics import mean

import pandas as pd

from .backtest import DEFAULT_STARTING_CAPITAL, run_backtest
from .strategy import validate_sessions

SELECTION_OBJECTIVES = ("net_return", "sharpe_ratio")


def _session_count(value, label, minimum=2):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f"{label} must be an integer of at least {minimum}.")
    return int(value)


def parameter_grid(short_windows, long_windows):
    """Return valid short/long pairs, ordered for deterministic selection."""
    axes = []
    for values, label in ((short_windows, "Short window"), (long_windows, "Long window")):
        axis = [_session_count(value, label, minimum=1) for value in values]
        if not axis or len(axis) != len(set(axis)):
            raise ValueError(f"{label} grid must be nonempty and contain no duplicates.")
        axes.append(sorted(axis))
    pairs = [(short, long) for short, long in product(*axes) if short < long]
    if not pairs:
        raise ValueError("Grid must contain at least one pair with short_window < long_window.")
    return pairs


def select_candidate(candidates, objective):
    """Maximize a predeclared training metric, preferring smaller windows on ties."""
    if objective not in SELECTION_OBJECTIVES:
        raise ValueError("Selection objective must be net_return or sharpe_ratio.")
    eligible = [
        candidate for candidate in candidates
        if candidate["metrics"][objective] is not None and math.isfinite(candidate["metrics"][objective])
    ]
    if not eligible:
        raise ValueError(f"No candidate has a defined training {objective}.")
    return min(eligible, key=lambda candidate: (
        -candidate["metrics"][objective],
        candidate["parameters"]["short_window"],
        candidate["parameters"]["long_window"],
    ))


def _cost_scenarios(scenarios):
    validated = []
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != {"fee_bps", "slippage_bps"}:
            raise ValueError("Each cost scenario requires fee_bps and slippage_bps.")
        for value in scenario.values():
            if (isinstance(value, bool) or not isinstance(value, Real)
                    or not math.isfinite(value) or not 0 <= value < 10_000):
                raise ValueError("Scenario costs must be finite basis points between 0 and 10,000.")
        if scenario in validated:
            raise ValueError("Cost scenarios must be unique.")
        validated.append(dict(scenario))
    return validated


def _boundary(bars, start, stop):
    return {
        "start": bars.index[start].date().isoformat(),
        "end": bars.index[stop - 1].date().isoformat(),
        "sessions": stop - start,
    }


def _fit(bars, start, stop, warmup, grid, objective, execution):
    # Slice off evaluation and later observations before scoring any candidate.
    history = bars.iloc[start - warmup:stop]
    candidates = []
    for short, long in grid:
        parameters = {"short_window": short, "long_window": long}
        result = run_backtest(history, start=bars.index[start], **parameters, **execution)
        candidates.append({"parameters": parameters, "metrics": result.strategy.metrics})
    return {
        "training": _boundary(bars, start, stop),
        "candidates": candidates,
        "selected": select_candidate(candidates, objective),
        "training_benchmark": result.benchmark.metrics,
    }


def _growth(net_return, sessions):
    if net_return == -1:
        return -1.0
    return math.expm1(math.log1p(net_return) / sessions)


def _evaluate(bars, start, stop, warmup, fit, execution, scenarios):
    history = bars.iloc[start - warmup:stop]
    parameters = fit["selected"]["parameters"]
    result = run_backtest(history, start=bars.index[start], **parameters, **execution)
    strategy, benchmark = result.strategy.metrics, result.benchmark.metrics
    train = fit["selected"]["metrics"]
    train_benchmark = fit["training_benchmark"]
    train_sessions = fit["training"]["sessions"]
    scored_sessions = stop - start
    train_excess = _growth(train["net_return"], train_sessions) - _growth(
        train_benchmark["net_return"], train_sessions,
    )
    evaluation_excess = _growth(strategy["net_return"], scored_sessions) - _growth(
        benchmark["net_return"], scored_sessions,
    )
    sensitivity = []
    for scenario in scenarios:
        stressed = run_backtest(history, start=bars.index[start], **parameters, **(execution | scenario))
        sensitivity.append({
            **scenario, "strategy": stressed.strategy.metrics, "benchmark": stressed.benchmark.metrics,
        })
    return {
        "evaluation": _boundary(bars, start, stop),
        "strategy": strategy,
        "benchmark": benchmark,
        "deterioration": {
            "evaluation_minus_training_net_return": strategy["net_return"] - train["net_return"],
            "evaluation_minus_training_sharpe": (
                None if train["sharpe_ratio"] is None or strategy["sharpe_ratio"] is None
                else strategy["sharpe_ratio"] - train["sharpe_ratio"]
            ),
            "training_excess_growth_per_session": train_excess,
            "evaluation_excess_growth_per_session": evaluation_excess,
            "evaluation_minus_training_excess_growth_per_session": evaluation_excess - train_excess,
        },
        "cost_sensitivity": sensitivity,
    }


def _diagnostics(folds, final_fit):
    winners = [tuple(fold["selected"]["parameters"][name] for name in ("short_window", "long_window"))
               for fold in folds]
    counts = Counter(winners)
    beats = sum(fold["strategy"]["net_return"] > fold["benchmark"]["net_return"] for fold in folds)
    fold_trials = sum(len(fold["candidates"]) for fold in folds)
    return {
        "evaluation_folds": len(folds),
        "folds_outperforming_benchmark": beats,
        "benchmark_outperformance_rate": beats / len(folds),
        "parameter_selection_counts": [
            {"short_window": short, "long_window": long, "count": counts[short, long]}
            for short, long in sorted(counts)
        ],
        "parameter_switches_between_folds": sum(left != right for left, right in zip(winners, winners[1:])),
        "walk_forward_candidate_attempts": fold_trials,
        "final_refit_candidate_attempts": len(final_fit["candidates"]),
        "total_candidate_attempts": fold_trials + len(final_fit["candidates"]),
        "mean_evaluation_minus_training_excess_growth_per_session": mean(
            fold["deterioration"]["evaluation_minus_training_excess_growth_per_session"] for fold in folds
        ),
    }


def run_development(
    bars, *, train_sessions, evaluation_sessions, holdout_sessions, short_windows, long_windows,
    mode="rolling", objective="net_return", starting_capital=DEFAULT_STARTING_CAPITAL,
    fee_bps=0, slippage_bps=0, cost_scenarios=(),
):
    """Select on each training window and score the next disjoint period."""
    train_sessions = _session_count(train_sessions, "Training sessions")
    evaluation_sessions = _session_count(evaluation_sessions, "Evaluation sessions")
    holdout_sessions = _session_count(holdout_sessions, "Holdout sessions")
    if mode not in ("rolling", "expanding"):
        raise ValueError("Training mode must be rolling or expanding.")
    if objective not in SELECTION_OBJECTIVES:
        raise ValueError("Selection objective must be net_return or sharpe_ratio.")
    grid = parameter_grid(short_windows, long_windows)
    warmup = max(long for _, long in grid)
    validate_sessions(bars.index)
    first = warmup + train_sessions
    if len(bars) < first + evaluation_sessions:
        raise ValueError("Insufficient development history for warm-up, training, and a full evaluation fold.")
    scenarios = _cost_scenarios(cost_scenarios)
    execution = {"starting_capital": starting_capital, "fee_bps": fee_bps, "slippage_bps": slippage_bps}
    folds = []
    for start in range(first, len(bars) - evaluation_sessions + 1, evaluation_sessions):
        stop = start + evaluation_sessions
        train_start = start - train_sessions if mode == "rolling" else warmup
        fit = _fit(bars, train_start, start, warmup, grid, objective, execution)
        folds.append(fit | _evaluate(bars, start, stop, warmup, fit, execution, scenarios))

    final_start = len(bars) - train_sessions if mode == "rolling" else warmup
    final_fit = _fit(bars, final_start, len(bars), warmup, grid, objective, execution)
    return {
        "grid": [{"short_window": short, "long_window": long} for short, long in grid],
        "folds": folds,
        "diagnostics": _diagnostics(folds, final_fit),
        "frozen": final_fit | {"holdout_sessions": holdout_sessions, "warmup_sessions": warmup},
    }


def run_holdout(
    development_bars, holdout_bars, frozen, *, starting_capital=DEFAULT_STARTING_CAPITAL,
    fee_bps=0, slippage_bps=0, cost_scenarios=(),
):
    """Score only the already selected parameters on a separate later snapshot."""
    validate_sessions(development_bars.index)
    validate_sessions(holdout_bars.index)
    warmup = frozen["warmup_sessions"]
    if len(development_bars) < warmup or len(holdout_bars) != frozen["holdout_sessions"]:
        raise ValueError("Holdout requires the frozen number of sessions and development warm-up history.")
    if (development_bars.index[-1] >= holdout_bars.index[0]
            or development_bars.index[-1].date().isoformat() != frozen["training"]["end"]):
        raise ValueError("Holdout sessions must be strictly later than the frozen development period.")
    execution = {"starting_capital": starting_capital, "fee_bps": fee_bps, "slippage_bps": slippage_bps}
    bars = pd.concat([development_bars.iloc[-warmup:], holdout_bars])
    return {"training": frozen["training"], "selected": frozen["selected"]} | _evaluate(
        bars, warmup, len(bars), warmup, frozen, execution, _cost_scenarios(cost_scenarios),
    )
