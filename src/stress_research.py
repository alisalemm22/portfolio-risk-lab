"""Replay configured historical scenarios using a local adjusted-price snapshot."""

import argparse
from datetime import date
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re

from .data import PRICE_ADJUSTMENT_POLICY
from .research import code_version, read_snapshot
from .research_inputs import configured_session_calendar, read_config, validate_session_coverage
from .stress import POLICIES, PNL_RELATIVE_TOLERANCE, RECOVERY_RELATIVE_TOLERANCE, replay_scenario


def _date(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{label} must use YYYY-MM-DD.")
    return date.fromisoformat(value)


def _validate_scenarios(scenarios):
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("Provide at least one named scenario.")
    names = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict) or set(scenario) != {"name", "description", "start", "end"}:
            raise ValueError("Each scenario must specify name, description, start, and end.")
        for field in ("name", "description"):
            if not isinstance(scenario[field], str) or not scenario[field].strip():
                raise ValueError(f"Scenario {field} must be nonempty.")
        if scenario["name"] in names:
            raise ValueError("Scenario names must be unique.")
        names.add(scenario["name"])
        start = _date(scenario["start"], "Scenario start")
        end = _date(scenario["end"], "Scenario end")
        if start > end:
            raise ValueError("Scenario start must be on or before its end.")


def run_stress_experiment(config_path):
    """Compute every specified replay and record the inputs needed to reproduce them."""
    config_path = Path(config_path)
    config = read_config(config_path)
    required = {"snapshot", "weights", "initial_capital", "currency", "price_adjustment",
                "exposure_as_of", "scenarios"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Stress configuration requires: {', '.join(sorted(required))}.")
    unknown = config.keys() - required - {"policies", "benchmark", "provenance", "session_calendar"}
    if unknown:
        raise ValueError(f"Unknown stress configuration fields: {', '.join(sorted(unknown))}.")
    if config["price_adjustment"] != PRICE_ADJUSTMENT_POLICY:
        raise ValueError(f"Price adjustment must be {PRICE_ADJUSTMENT_POLICY}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if not isinstance(config["snapshot"], str) or not config["snapshot"].strip():
        raise ValueError("Snapshot must be a path to a local CSV file.")
    if "provenance" in config and not isinstance(config["provenance"], dict):
        raise ValueError("Snapshot provenance must be a JSON object.")
    if not isinstance(config["weights"], dict) or not config["weights"]:
        raise ValueError("Weights must be a nonempty mapping from ticker to weight.")
    benchmark = config.get("benchmark")
    if benchmark is not None and (not isinstance(benchmark, str) or not benchmark.strip()):
        raise ValueError("Benchmark must be a nonempty ticker symbol or null.")
    _date(config["exposure_as_of"], "Exposure as-of date")
    _validate_scenarios(config["scenarios"])
    policies = config.get("policies", list(POLICIES))
    if (not isinstance(policies, list) or not policies
            or any(policy not in POLICIES for policy in policies)
            or len(policies) != len(set(policies))):
        raise ValueError("Policies must be a nonempty list of distinct buy_and_hold or daily_rebalanced values.")

    snapshot = (config_path.parent / config["snapshot"]).read_bytes()
    prices = read_snapshot(snapshot)
    prices = prices.mask(prices.eq(""))
    calendar = configured_session_calendar(config, config_path)
    results = []
    for scenario in config["scenarios"]:
        try:
            runs = [replay_scenario(
                prices, config["weights"], initial_capital=config["initial_capital"],
                exposure_as_of=config["exposure_as_of"], start=scenario["start"], end=scenario["end"],
                policy=policy, benchmark=benchmark,
            ) for policy in policies]
            initial_session = runs[0]["initial_price_date"]
            coverage = validate_session_coverage(
                prices.loc[initial_session:scenario["end"]].index, calendar,
            )
        except ValueError as error:
            raise ValueError(f"Scenario {scenario['name']!r}: {error}") from error
        results.append({**scenario, "session_coverage": coverage, "runs": runs})
    return {
        "schema_version": 1,
        "experiment": config | {"policies": policies, "benchmark": benchmark},
        "snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "assumptions": {
            "interpretation": "apply_declared_exposures_to_historical_returns",
            "return_convention": "daily_close_to_close_simple",
            "portfolio": "long_only_fully_invested",
            "fractional_holdings": True,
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
        "code": code_version((
            "data.py", "portfolio.py", "research.py", "research_inputs.py", "strategy.py", "stress.py",
            "stress_plots.py", "stress_research.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "yfinance")},
        },
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to stress experiment JSON")
    parser.add_argument("--output", type=Path, help="New file for the JSON report")
    parser.add_argument("--artifacts-dir", type=Path, help="Folder for optional CSV tables and PNG plots")
    args = parser.parse_args()
    try:
        report = run_stress_experiment(args.config)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.artifacts_dir:
            from .stress_plots import write_stress_artifacts

            write_stress_artifacts(report, args.artifacts_dir)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
