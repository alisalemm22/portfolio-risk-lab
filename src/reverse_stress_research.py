"""Optimize and report reverse stress scenarios using local factor snapshots."""

import argparse
from datetime import date
from importlib.metadata import version
import json
import math
from pathlib import Path
import platform
import re

import pandas as pd

from .factor_research import load_factor_snapshots
from .factors import fit_factor_model
from .research import code_version
from .research_inputs import read_config
from .reverse_stress import solve_reverse_stress


MATERIAL_SHOCK_CHANGE = 0.5


def _validate_config(config):
    required = {"asset_snapshot", "factor_snapshot", "weights", "factor_units", "as_of",
                "estimation_window", "currency", "initial_capital", "target_losses"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Reverse stress configuration requires: {', '.join(sorted(required))}.")
    optional = {"factor_bounds", "sensitivity_windows", "bound_scenarios", "session_calendar", "provenance"}
    unknown = config.keys() - required - optional
    if unknown:
        raise ValueError(f"Unknown reverse stress configuration fields: {', '.join(sorted(unknown))}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if not isinstance(config["as_of"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config["as_of"]):
        raise ValueError("As-of date must use YYYY-MM-DD.")
    for label in ("asset_snapshot", "factor_snapshot"):
        if not isinstance(config[label], str) or not config[label].strip():
            raise ValueError(f"{label} must be a path to a local CSV file.")
    if "provenance" in config and not isinstance(config["provenance"], dict):
        raise ValueError("Snapshot provenance must be a JSON object.")
    if not isinstance(config["target_losses"], list) or not config["target_losses"]:
        raise ValueError("Provide at least one target loss.")
    if not isinstance(config.get("factor_bounds", {}), dict):
        raise ValueError("Factor bounds must be a mapping from factor names to constraints.")
    windows = config.get("sensitivity_windows", [])
    if (not isinstance(windows, list) or any(type(window) is not int or window < 2 for window in windows)
            or len(set(windows)) != len(windows) or config["estimation_window"] in windows):
        raise ValueError("Sensitivity windows must be distinct integers different from the primary window.")
    alternatives = config.get("bound_scenarios", [])
    if not isinstance(alternatives, list):
        raise ValueError("Bound scenarios must be a list.")
    names = set()
    for alternative in alternatives:
        if not isinstance(alternative, dict) or set(alternative) != {"name", "factor_bounds"}:
            raise ValueError("Each bound scenario must specify name and factor_bounds.")
        name = alternative["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Bound scenario names must be nonempty and unique.")
        if not isinstance(alternative["factor_bounds"], dict):
            raise ValueError("Each bound scenario must provide a complete factor bounds mapping.")
        names.add(name)


def _run_variant(config, model, window, bounds, *, name, kind, covariance_assumption="correlated"):
    outcomes = [
        solve_reverse_stress(
            model, initial_capital=config["initial_capital"], target_loss=loss,
            factor_bounds=bounds, covariance_assumption=covariance_assumption,
        )
        for loss in config["target_losses"]
    ]
    return {
        "name": name,
        "kind": kind,
        "covariance_assumption": covariance_assumption,
        "estimation_window": window,
        "estimation": model["estimation"],
        "portfolio_betas": model["portfolio_betas"],
        "factor_bounds": bounds,
        "outcomes": outcomes,
    }


def _compare_variants(variants, base_model):
    scale = {factor: math.sqrt(row[factor]) for factor, row in base_model["factor_covariance"].items()}
    primary = variants[0]
    comparisons = []
    for variant in variants[1:]:
        for baseline, alternative in zip(primary["outcomes"], variant["outcomes"], strict=True):
            status_change = baseline["status"] != alternative["status"]
            before, after = baseline["solution"], alternative["solution"]
            changes = {}
            if before is not None and after is not None:
                changes = {
                    factor: (after["factor_shocks"][factor]["value"] - before["factor_shocks"][factor]["value"])
                    / standard_deviation
                    for factor, standard_deviation in scale.items()
                }
            largest = max(map(abs, changes.values()), default=None)
            comparisons.append({
                "variant": variant["name"],
                "target_loss_fraction": baseline["target_loss_fraction"],
                "primary_status": baseline["status"],
                "variant_status": alternative["status"],
                "status_change": status_change,
                "shock_changes_in_primary_standard_deviations": changes,
                "largest_shock_change_in_primary_standard_deviations": largest,
                "material_change": status_change or (largest is not None and largest >= MATERIAL_SHOCK_CHANGE),
            })
    return comparisons


def run_reverse_stress_experiment(config_path):
    """Run all configured thresholds and one-at-a-time sensitivity comparisons."""
    config_path = Path(config_path)
    config = read_config(config_path)
    _validate_config(config)
    as_of = pd.Timestamp(date.fromisoformat(config["as_of"]))
    assets, factors, coverage, hashes = load_factor_snapshots(config_path, config, as_of=as_of)
    config = {"factor_bounds": {}, "sensitivity_windows": [], "bound_scenarios": []} | config
    base_window = config["estimation_window"]
    bounds = config["factor_bounds"]
    model_arguments = {"factor_units": config["factor_units"], "as_of": as_of}
    model = fit_factor_model(
        assets, factors, config["weights"], estimation_window=base_window, **model_arguments,
    )

    variants = [
        _run_variant(config, model, base_window, bounds, name="Primary", kind="primary"),
        _run_variant(
            config, model, base_window, bounds, name="Independent covariance",
            kind="independent_covariance", covariance_assumption="independent",
        ),
    ]
    for window in config["sensitivity_windows"]:
        fitted = fit_factor_model(
            assets, factors, config["weights"], estimation_window=window, **model_arguments,
        )
        variants.append(_run_variant(
            config, fitted, window, bounds, name=f"Window: {window} sessions", kind="estimation_window",
        ))
    for scenario in config["bound_scenarios"]:
        variants.append(_run_variant(
            config, model, base_window, scenario["factor_bounds"], name=f"Bounds: {scenario['name']}", kind="bounds",
        ))
    return {
        "schema_version": 1,
        "experiment": config,
        "snapshot_sha256": hashes,
        "session_coverage": coverage,
        "assumptions": {
            "factor_estimator": "daily_ordinary_least_squares_with_intercept",
            "factor_availability": "inputs_assumed_available_by_their_labeled_session_close",
            "shock_horizon": "single_period_incremental_linear_impact",
            "baseline_intercept_and_residual_excluded_from_shock": True,
            "currency_conversion": False,
            "shock_magnitude": "mahalanobis_distance_not_a_probability",
            "sensitivity_design": "one_input_axis_at_a_time_relative_to_primary",
            "material_shock_change_in_primary_standard_deviations": MATERIAL_SHOCK_CHANGE,
        },
        "code": code_version((
            "data.py", "factor_research.py", "factors.py", "portfolio.py", "research.py",
            "research_inputs.py", "reverse_stress.py", "reverse_stress_plots.py",
            "reverse_stress_research.py", "strategy.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "scipy", "yfinance")},
        },
        "results": {
            "model": model,
            "variants": variants,
            "sensitivity": _compare_variants(variants, model),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to reverse stress experiment JSON")
    parser.add_argument("--output", type=Path, help="New file for the JSON report")
    parser.add_argument("--artifacts-dir", type=Path, help="Folder for optional CSV reports and PNG plots")
    args = parser.parse_args()
    try:
        report = run_reverse_stress_experiment(args.config)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.artifacts_dir:
            from .reverse_stress_plots import write_reverse_artifacts

            write_reverse_artifacts(report, args.artifacts_dir)
    except (OSError, ValueError, TypeError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
