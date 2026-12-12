"""Run chronological reliability experiments and a separately frozen holdout."""

import argparse
from datetime import date
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re

import pandas as pd

from .backtest import DEFAULT_STARTING_CAPITAL
from .portfolio import RISK_FREE_RATE, TRADING_DAYS_PER_YEAR
from .reliability import run_development, run_holdout
from .research import code_version, read_snapshot
from .research_inputs import (
    configured_session_calendar,
    decode_json,
    read_config,
    validate_session_coverage,
)
from .strategy_research import PRICE_BASIS


SNAPSHOT_FIELDS = {"snapshot", "ticker", "currency", "price_basis"}
HOLDOUT_BOUNDS = ("holdout_start", "holdout_end")
REQUIRED_SETTINGS = {
    "train_sessions", "evaluation_sessions", "holdout_sessions", "short_windows", "long_windows",
}
DEFAULT_SETTINGS = {
    "mode": "rolling",
    "objective": "net_return",
    "starting_capital": DEFAULT_STARTING_CAPITAL,
    "fee_bps": 0,
    "slippage_bps": 0,
    "cost_scenarios": [],
}
EXECUTION_FIELDS = ("starting_capital", "fee_bps", "slippage_bps", "cost_scenarios")


def _read_bars(snapshot):
    bars = read_snapshot(snapshot)
    if set(bars.columns) != {"Open", "Close"}:
        raise ValueError("Reliability snapshot must have Date, Open, and Close columns.")
    return bars


def _development_report(config_path):
    config_path = Path(config_path)
    config = read_config(config_path)
    required = SNAPSHOT_FIELDS | REQUIRED_SETTINGS | set(HOLDOUT_BOUNDS)
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Development configuration requires: {', '.join(sorted(required))}.")
    unknown = config.keys() - required - DEFAULT_SETTINGS.keys() - {"session_calendar"}
    if unknown:
        raise ValueError(f"Unknown development configuration fields: {', '.join(sorted(unknown))}.")
    if config["price_basis"] != PRICE_BASIS:
        raise ValueError(f"Price basis must be {PRICE_BASIS}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    for key in ("snapshot", "ticker"):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f"{key.capitalize()} must be a nonempty string.")
    for key in HOLDOUT_BOUNDS:
        if not isinstance(config[key], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config[key]):
            raise ValueError("Holdout boundaries must use YYYY-MM-DD.")
    holdout_start, holdout_end = (date.fromisoformat(config[key]) for key in HOLDOUT_BOUNDS)

    snapshot = (config_path.parent / config["snapshot"]).read_bytes()
    bars = _read_bars(snapshot)
    if bars.empty or not bars.index[-1].date() < holdout_start < holdout_end:
        raise ValueError("Holdout start and end must be ordered after the development snapshot.")
    calendar = configured_session_calendar(config, config_path)
    coverage = validate_session_coverage(bars.index, calendar)
    planned_holdout = None
    if calendar is not None:
        sessions = calendar[(calendar > bars.index[-1]) & (calendar <= pd.Timestamp(holdout_end))]
        planned_holdout = [session.date().isoformat() for session in sessions]
        if (
            not planned_holdout
            or len(planned_holdout) != config["holdout_sessions"]
            or planned_holdout[0] != config["holdout_start"]
            or planned_holdout[-1] != config["holdout_end"]
        ):
            raise ValueError("Session calendar must provide the frozen holdout dates and session count immediately after development.")
    core_settings = REQUIRED_SETTINGS | DEFAULT_SETTINGS.keys()
    settings = DEFAULT_SETTINGS | {key: value for key, value in config.items()
                                  if key in core_settings}
    result = run_development(bars, **settings)
    result["frozen"].update({key: config[key] for key in HOLDOUT_BOUNDS})
    result["frozen"]["planned_session_dates"] = planned_holdout
    report = {
        "schema_version": 1,
        "stage": "development",
        "experiment": config | settings,
        "development_snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "session_coverage": coverage,
        "assumptions": {
            "signal_time": "session_close",
            "execution_time": "next_available_open",
            "account_start": "same_capital_in_cash_for_each_scored_window",
            "position": "long_only_fractional_shares_or_cash",
            "final_position": "marked_at_final_close",
            "annual_risk_free_rate": RISK_FREE_RATE,
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
            "holdout_protocol": (
                "Keep the holdout unseen until development is frozen. "
                "Do not tune settings after seeing holdout results."
            ),
        },
        "code": code_version((
            "backtest.py", "data.py", "portfolio.py", "reliability.py", "reliability_plots.py",
            "reliability_research.py", "research.py", "research_inputs.py", "strategy.py",
            "strategy_research.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("matplotlib", "numpy", "pandas", "yfinance")},
        },
        **result,
    }
    return report, bars, calendar


def run_development_experiment(config_path):
    """Create the saved report before accessing the separate holdout."""
    report, _, _ = _development_report(config_path)
    return report


def run_holdout_experiment(config_path, development_path, holdout_path):
    """Verify the freeze, then score a separate later snapshot."""
    development_bytes = Path(development_path).read_bytes()
    frozen_report = decode_json(development_bytes)
    reproduced, development_bars, calendar = _development_report(config_path)
    if frozen_report != reproduced:
        raise ValueError("Saved development report does not match the current inputs, code, and results.")

    holdout_bytes = Path(holdout_path).read_bytes()
    holdout_bars = _read_bars(holdout_bytes)
    frozen = frozen_report["frozen"]
    if (holdout_bars.empty
            or holdout_bars.index[0].date().isoformat() != frozen["holdout_start"]
            or holdout_bars.index[-1].date().isoformat() != frozen["holdout_end"]):
        raise ValueError("Holdout snapshot must begin and end on the frozen dates.")
    coverage = validate_session_coverage(development_bars.index[-1:].append(holdout_bars.index), calendar)
    execution = {key: frozen_report["experiment"][key] for key in EXECUTION_FIELDS}
    result = run_holdout(development_bars, holdout_bars, frozen, **execution)
    return {
        "schema_version": 1,
        "stage": "holdout",
        "experiment": frozen_report["experiment"],
        "development_snapshot_sha256": frozen_report["development_snapshot_sha256"],
        "development_report_sha256": hashlib.sha256(development_bytes).hexdigest(),
        "holdout_snapshot_sha256": hashlib.sha256(holdout_bytes).hexdigest(),
        "session_coverage": coverage,
        "assumptions": frozen_report["assumptions"],
        "code": frozen_report["code"],
        "dependencies": frozen_report["dependencies"],
        **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    development = stages.add_parser("development", help="Select parameters using development data")
    development.add_argument("config", type=Path)
    development.add_argument("--output", type=Path, required=True, help="New file for the frozen report")
    development.add_argument("--plots-dir", type=Path, help="Folder for optional PNG and CSV outputs")
    holdout = stages.add_parser("holdout", help="Verify the frozen report and score the later snapshot")
    holdout.add_argument("config", type=Path)
    holdout.add_argument("development_report", type=Path)
    holdout.add_argument("holdout_snapshot", type=Path)
    holdout.add_argument("--output", type=Path, help="New file for the holdout report")
    args = parser.parse_args()
    try:
        if args.stage == "development":
            report = run_development_experiment(args.config)
        else:
            report = run_holdout_experiment(args.config, args.development_report, args.holdout_snapshot)
        output = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
        if args.output is None:
            print(output)
        else:
            with args.output.open("x", encoding="utf-8") as file:
                file.write(output + "\n")
        if args.stage == "development" and args.plots_dir:
            from .reliability_plots import write_development_figures

            write_development_figures(report, args.plots_dir)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
