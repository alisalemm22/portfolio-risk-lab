"""Analyze point-in-time ETF exposures from a local holdings snapshot."""

import argparse
import csv
from datetime import date
import hashlib
from importlib.metadata import version
import io
import json
import math
from pathlib import Path
import platform
import re

from .etf_exposure import WEIGHT_TOLERANCE, analyze_exposure, apply_exposure_shock
from .research import code_version
from .research_inputs import decode_json


HOLDINGS_FIELDS = (
    "fund_id", "fund_ticker", "security_id", "ticker", "issuer_id", "issuer_name",
    "security_type", "weight", "sector", "industry", "effective_date",
    "publication_date", "source", "provenance",
)


def read_holdings_snapshot(snapshot):
    """Parse named holdings fields without editing dates or normalizing weights."""
    reader = csv.reader(io.StringIO(snapshot.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if len(header) != len(HOLDINGS_FIELDS) or set(header) != set(HOLDINGS_FIELDS):
        raise ValueError("Holdings CSV must contain each field exactly once: " + ", ".join(HOLDINGS_FIELDS) + ".")
    holdings = []
    for row in reader:
        if len(row) != len(header):
            raise ValueError(f"Holdings CSV line {reader.line_num} must have one value per field.")
        record = dict(zip(header, row, strict=True))
        try:
            weight = float(record["weight"])
        except ValueError as error:
            raise ValueError(f"Holdings CSV line {reader.line_num} needs a numeric weight.") from error
        if not math.isfinite(weight):
            raise ValueError(f"Holdings CSV line {reader.line_num} needs a finite weight.")
        record["weight"] = weight
        holdings.append(record)
    return holdings


def _validate_config(config):
    required = {"weights", "securities", "as_of"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"ETF exposure configuration requires: {', '.join(sorted(required))}.")
    optional = {
        "holdings_snapshot", "max_depth", "max_age_days", "allow_unknown_publication",
        "currency", "provenance", "scenarios",
    }
    unknown = config.keys() - required - optional
    if unknown:
        raise ValueError(f"Unknown ETF exposure configuration fields: {', '.join(sorted(unknown))}.")
    if not isinstance(config["as_of"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config["as_of"]):
        raise ValueError("As-of date must use YYYY-MM-DD.")
    date.fromisoformat(config["as_of"])
    snapshot = config.get("holdings_snapshot")
    if snapshot is not None and (not isinstance(snapshot, str) or not snapshot.strip()):
        raise ValueError("Holdings snapshot must be a path to a local CSV file or null.")
    currency = config.get("currency")
    if currency is not None and (not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency)):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if "provenance" in config and not isinstance(config["provenance"], dict):
        raise ValueError("Snapshot provenance must be a JSON object.")

    scenarios = config.get("scenarios", [])
    if not isinstance(scenarios, list):
        raise ValueError("Exposure scenarios must be a list.")
    names = set()
    required_scenario = {"name", "initial_capital"}
    optional_scenario = {"issuer_shocks", "sector_shocks", "min_known_coverage"}
    for scenario in scenarios:
        if (not isinstance(scenario, dict) or not required_scenario <= scenario.keys()
                or scenario.keys() - required_scenario - optional_scenario):
            raise ValueError("Each exposure scenario needs name and initial_capital, with optional shock mappings and coverage.")
        name = scenario["name"]
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Exposure scenario names must be nonempty and unique.")
        names.add(name)


def run_etf_experiment(config_path):
    """Generate reproducible exposure and hypothetical shock reports."""
    config_path = Path(config_path)
    config_bytes = config_path.read_bytes()
    config = decode_json(config_bytes)
    _validate_config(config)
    settings = {
        "holdings_snapshot": None,
        "currency": None,
        "max_depth": 4,
        "max_age_days": 90,
        "allow_unknown_publication": False,
        "scenarios": [],
    } | config
    snapshot_hash = None
    holdings = []
    if settings["holdings_snapshot"] is not None:
        snapshot = (config_path.parent / settings["holdings_snapshot"]).read_bytes()
        holdings = read_holdings_snapshot(snapshot)
        snapshot_hash = hashlib.sha256(snapshot).hexdigest()

    exposure = analyze_exposure(
        settings["weights"], settings["securities"], holdings, as_of=settings["as_of"],
        max_depth=settings["max_depth"], max_age_days=settings["max_age_days"],
        allow_unknown_publication=settings["allow_unknown_publication"],
    )
    scenarios = []
    for scenario in settings["scenarios"]:
        arguments = {key: value for key, value in scenario.items() if key != "name"}
        try:
            result = apply_exposure_shock(exposure, **arguments)
        except ValueError as error:
            raise ValueError(f"Scenario {scenario['name']!r}: {error}") from error
        scenarios.append({"name": scenario["name"], **result})
    return {
        "schema_version": 1,
        "experiment": settings,
        "snapshot_sha256": {
            "config": hashlib.sha256(config_bytes).hexdigest(),
            "holdings_snapshot": snapshot_hash,
        },
        "assumptions": {
            "exposure_basis": "absolute_weights_of_portfolio_capital",
            "partial_snapshot_weights_are_not_normalized": True,
            "overlap": "sum_of_minimum_shared_issuer_weights",
            "publication_cutoff": "through_the_as_of_calendar_date",
            "shock_returns": "single_period_simple_decimal_returns",
            "shock_precedence": "issuer_overrides_sector",
            "known_non_equity_shock": "held_unchanged_in_equity_only_scenarios",
            "weight_reconciliation_absolute_tolerance": WEIGHT_TOLERANCE,
            "currency_conversion": False,
        },
        "code": code_version((
            "etf_exposure.py", "etf_plots.py", "etf_research.py", "research.py", "research_inputs.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "yfinance")},
        },
        "results": {"exposure": exposure, "scenarios": scenarios},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to ETF exposure experiment JSON")
    parser.add_argument("--output", type=Path, help="New file for the JSON report")
    parser.add_argument("--artifacts-dir", type=Path, help="Folder for optional CSV and PNG reports")
    args = parser.parse_args()
    try:
        report = run_etf_experiment(args.config)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.artifacts_dir:
            from .etf_plots import write_etf_artifacts

            write_etf_artifacts(report, args.artifacts_dir)
    except (OSError, ValueError, TypeError, OverflowError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
