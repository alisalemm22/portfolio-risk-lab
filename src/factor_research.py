"""Fit daily factor sensitivities and apply hypothetical shocks using offline data."""

import argparse
from datetime import date
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re

import pandas as pd

from .factors import apply_factor_shock, fit_factor_model
from .research import code_version, read_snapshot
from .research_inputs import configured_session_calendar, read_config, validate_session_coverage


RELATIVE_RANGE_THRESHOLD = 0.5
ZERO_BETA_TOLERANCE = 1e-12


def _validate_config(config):
    required = {"asset_snapshot", "factor_snapshot", "weights", "factor_units", "as_of",
                "estimation_window", "currency", "initial_capital", "scenarios"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Factor configuration requires: {', '.join(sorted(required))}.")
    unknown = config.keys() - required - {"sensitivity_windows", "session_calendar", "provenance"}
    if unknown:
        raise ValueError(f"Unknown factor configuration fields: {', '.join(sorted(unknown))}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if not isinstance(config["as_of"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config["as_of"]):
        raise ValueError("As-of date must use YYYY-MM-DD.")
    for label in ("asset_snapshot", "factor_snapshot"):
        if not isinstance(config[label], str) or not config[label].strip():
            raise ValueError(f"{label} must be a path to a local CSV file.")
    if "provenance" in config and not isinstance(config["provenance"], dict):
        raise ValueError("Snapshot provenance must be a JSON object.")
    windows = config.get("sensitivity_windows", [])
    if (not isinstance(windows, list) or any(type(window) is not int or window < 2 for window in windows)
            or len(set(windows)) != len(windows) or config["estimation_window"] in windows):
        raise ValueError("Sensitivity windows must be distinct integers different from the primary window.")

    scenarios = config["scenarios"]
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("Provide at least one named factor scenario.")
    names = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != {"name", "shocks"}:
            raise ValueError("Each scenario must specify name and shocks.")
        name = scenario["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Scenario names must be nonempty and unique.")
        names.add(name)


def _scenario_results(model, scenarios, initial_capital):
    results = []
    for scenario in scenarios:
        try:
            shock = apply_factor_shock(model, scenario["shocks"], initial_capital=initial_capital)
        except ValueError as error:
            raise ValueError(f"Scenario {scenario['name']!r}: {error}") from error
        results.append({"name": scenario["name"], **shock})
    return results


def _beta_stability(exposures):
    results = {}
    for factor in exposures[0]:
        values = [exposure[factor] for exposure in exposures]
        low, high = min(values), max(values)
        scale = max(abs(low), abs(high))
        sign_reversal = low < -ZERO_BETA_TOLERANCE and high > ZERO_BETA_TOLERANCE
        relative_range = (high - low) / scale if scale > ZERO_BETA_TOLERANCE else None
        results[factor] = {
            "min_beta": low,
            "max_beta": high,
            "relative_range": relative_range,
            "sign_reversal": sign_reversal,
            "unstable": sign_reversal or (
                relative_range is not None and relative_range > RELATIVE_RANGE_THRESHOLD
            ),
        }
    return results


def load_factor_snapshots(config_path, config, *, as_of):
    """Read the paired offline samples with shared coverage and hash conventions."""
    asset_bytes = (config_path.parent / config["asset_snapshot"]).read_bytes()
    factor_bytes = (config_path.parent / config["factor_snapshot"]).read_bytes()
    asset_returns, factor_observations = map(read_snapshot, (asset_bytes, factor_bytes))
    calendar = configured_session_calendar(config, config_path)
    coverage = {}
    for label, table in (("asset_snapshot", asset_returns), ("factor_snapshot", factor_observations)):
        if table.index.hasnans:
            raise ValueError(f"Dates must be present in {label}.")
        coverage[label] = validate_session_coverage(table.index[table.index <= as_of], calendar, end=as_of)
    snapshot_hashes = {
        "asset_snapshot": hashlib.sha256(asset_bytes).hexdigest(),
        "factor_snapshot": hashlib.sha256(factor_bytes).hexdigest(),
    }
    if calendar is not None:
        session_dates = "".join(f"{session.date().isoformat()}\n" for session in calendar)
        snapshot_hashes["calendar_sessions"] = hashlib.sha256(session_dates.encode("ascii")).hexdigest()
    return asset_returns, factor_observations, coverage, snapshot_hashes


def run_factor_experiment(config_path):
    """Reproduce estimation, window sensitivity, and forward shocks with provenance."""
    config_path = Path(config_path)
    config = read_config(config_path)
    _validate_config(config)
    as_of = pd.Timestamp(date.fromisoformat(config["as_of"]))
    asset_returns, factor_observations, coverage, snapshot_hashes = load_factor_snapshots(
        config_path, config, as_of=as_of,
    )
    settings = {"factor_units": config["factor_units"], "as_of": as_of}
    base_model = fit_factor_model(
        asset_returns, factor_observations, config["weights"],
        estimation_window=config["estimation_window"], **settings,
    )
    results = _scenario_results(base_model, config["scenarios"], config["initial_capital"])
    models = [base_model]
    windows = []
    alt_windows = config.get("sensitivity_windows", [])
    for window in alt_windows:
        model = fit_factor_model(
            asset_returns, factor_observations, config["weights"], estimation_window=window, **settings,
        )
        models.append(model)
        windows.append({
            "estimation_window": window,
            "estimation": model["estimation"],
            "portfolio_betas": model["portfolio_betas"],
            "asset_betas": {ticker: fit["betas"] for ticker, fit in model["asset_models"].items()},
            "scenario_impacts": _scenario_results(model, config["scenarios"], config["initial_capital"]),
        })

    return {
        "schema_version": 1,
        "experiment": config | {"sensitivity_windows": alt_windows},
        "snapshot_sha256": snapshot_hashes,
        "session_coverage": coverage,
        "assumptions": {
            "estimator": "daily_ordinary_least_squares_with_intercept",
            "coefficient_uncertainty": "ordinary_ols_standard_errors",
            "factor_frequency": "daily",
            "factor_availability": "inputs_assumed_available_by_their_labeled_session_close",
            "asset_returns": "daily_close_to_close_simple_decimal_returns",
            "shock_horizon": "single_period_incremental_linear_impact",
            "baseline_intercept_and_residual_excluded_from_shock": True,
            "currency_conversion": False,
            "beta_relative_range_threshold": RELATIVE_RANGE_THRESHOLD,
            "beta_zero_tolerance": ZERO_BETA_TOLERANCE,
        },
        "code": code_version((
            "data.py", "factor_plots.py", "factor_research.py", "factors.py", "portfolio.py",
            "research.py", "research_inputs.py", "strategy.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "yfinance")},
        },
        "results": {
            "model": base_model,
            "scenarios": results,
            "sensitivity": {
                "windows": windows,
                "portfolio_beta_stability": _beta_stability([model["portfolio_betas"] for model in models]),
                "asset_beta_stability": {
                    ticker: _beta_stability([model["asset_models"][ticker]["betas"] for model in models])
                    for ticker in base_model["asset_models"]
                },
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to factor experiment JSON")
    parser.add_argument("--output", type=Path, help="New file for the JSON report")
    parser.add_argument("--artifacts-dir", type=Path, help="Folder for optional CSV reports and PNG heatmap")
    args = parser.parse_args()
    try:
        report = run_factor_experiment(args.config)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.artifacts_dir:
            from .factor_plots import write_factor_artifacts

            write_factor_artifacts(report, args.artifacts_dir)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
