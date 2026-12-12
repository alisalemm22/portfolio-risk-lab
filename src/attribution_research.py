"""Reproduce an as-of portfolio risk attribution from an offline price snapshot."""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re

import pandas as pd

from .attribution import (
    RECONCILIATION_ABSOLUTE_TOLERANCE,
    RECONCILIATION_RELATIVE_TOLERANCE,
    ZERO_VOLATILITY_RELATIVE_TOLERANCE,
    analyze_risk,
)
from .data import PRICE_ADJUSTMENT_POLICY, get_daily_returns
from .portfolio import TRADING_DAYS_PER_YEAR
from .research import code_version, read_snapshot
from .research_inputs import configured_session_calendar, read_config, validate_session_coverage


def run_attribution_experiment(config_path):
    """Read the declared snapshot and record risk results with their provenance."""
    config_path = Path(config_path)
    config = read_config(config_path)
    required = {"snapshot", "weights", "currency", "price_adjustment", "as_of",
                "estimation_window", "rolling_window"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Attribution configuration requires: {', '.join(sorted(required))}.")
    unknown = config.keys() - required - {"correlation_threshold", "provenance", "session_calendar"}
    if unknown:
        raise ValueError(f"Unknown attribution configuration fields: {', '.join(sorted(unknown))}.")
    if config["price_adjustment"] != PRICE_ADJUSTMENT_POLICY:
        raise ValueError(f"Price adjustment must be {PRICE_ADJUSTMENT_POLICY}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if not isinstance(config["as_of"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config["as_of"]):
        raise ValueError("As-of date must use YYYY-MM-DD.")
    if not isinstance(config["snapshot"], str) or not config["snapshot"].strip():
        raise ValueError("Snapshot must be a path to a local CSV file.")
    if not isinstance(config["weights"], dict) or not config["weights"]:
        raise ValueError("Weights must be a nonempty mapping from ticker to weight.")
    if "provenance" in config and not isinstance(config["provenance"], dict):
        raise ValueError("Snapshot provenance must be a JSON object.")
    as_of = pd.Timestamp(config["as_of"])

    snapshot = (config_path.parent / config["snapshot"]).read_bytes()
    prices = read_snapshot(snapshot)
    if prices.index.hasnans:
        raise ValueError("Snapshot dates must be present.")
    missing = config["weights"].keys() - set(prices.columns)
    if missing:
        raise ValueError(f"Missing price data for tickers: {', '.join(sorted(missing))}.")
    unexpected = set(prices.columns) - config["weights"].keys()
    if unexpected:
        raise ValueError(f"Unexpected price data for tickers: {', '.join(sorted(unexpected))}.")
    # Apply the cutoff before parsing price values or calculating returns.
    prices = prices.loc[prices.index <= as_of, list(config["weights"])]
    daily_returns = get_daily_returns(prices)
    calendar = configured_session_calendar(config, config_path)
    coverage = validate_session_coverage(prices.index, calendar, end=as_of)
    threshold = config.get("correlation_threshold", 0.8)
    result = analyze_risk(
        daily_returns, config["weights"], as_of=as_of, estimation_window=config["estimation_window"],
        rolling_window=config["rolling_window"], correlation_threshold=threshold,
    )
    return {
        "schema_version": 1,
        "experiment": config | {"correlation_threshold": threshold},
        "snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "session_coverage": coverage,
        "assumptions": {
            "return_convention": "daily_close_to_close_simple",
            "covariance_convention": "daily_sample_covariance",
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
            "portfolio": "long_only_fully_invested_fixed_target_weights",
            "currency_conversion": False,
            "reconciliation_absolute_tolerance": RECONCILIATION_ABSOLUTE_TOLERANCE,
            "reconciliation_relative_tolerance": RECONCILIATION_RELATIVE_TOLERANCE,
            "zero_volatility_relative_tolerance": float(ZERO_VOLATILITY_RELATIVE_TOLERANCE),
        },
        "code": code_version((
            "attribution.py", "attribution_research.py", "attribution_plots.py", "data.py",
            "portfolio.py", "research.py", "research_inputs.py", "strategy.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "yfinance")},
        },
        "results": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to attribution experiment JSON")
    parser.add_argument("--output", type=Path, help="New file for the JSON report")
    parser.add_argument("--artifacts-dir", type=Path, help="Folder for optional CSV tables and PNG plots")
    args = parser.parse_args()
    try:
        report = run_attribution_experiment(args.config)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.artifacts_dir:
            from .attribution_plots import write_attribution_artifacts

            write_attribution_artifacts(report, args.artifacts_dir)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
