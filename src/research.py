"""Run a reproducible portfolio experiment against a local price snapshot."""

import argparse
import csv
import hashlib
from importlib.metadata import version
import io
import json
from pathlib import Path
import platform
import re
import subprocess

import pandas as pd

from .data import PRICE_ADJUSTMENT_POLICY, get_daily_returns
from .portfolio import (
    RISK_FREE_RATE,
    TRADING_DAYS_PER_YEAR,
    calculate_cumulative,
    calculate_metrics,
    calculate_portfolio_returns,
)
from .research_inputs import configured_session_calendar, read_config, validate_session_coverage


def read_snapshot(snapshot):
    """Parse a CSV with a Date column followed by named price columns."""
    rows = list(csv.reader(io.StringIO(snapshot.decode("utf-8"))))
    if not rows or len(rows[0]) < 2 or rows[0][0] != "Date":
        raise ValueError("Snapshot must start with a Date column followed by ticker columns.")
    header, *prices = rows
    if len(set(header)) != len(header) or any(not ticker.strip() for ticker in header[1:]):
        raise ValueError("Snapshot ticker columns must be nonempty and unique.")
    if any(len(row) != len(header) for row in prices):
        raise ValueError("Every snapshot row must have one field per column.")
    dates = pd.to_datetime([row[0] for row in prices], format="%Y-%m-%d", errors="raise")
    return pd.DataFrame([row[1:] for row in prices], index=dates, columns=header[1:])


def code_version(files=("data.py", "portfolio.py", "research.py", "research_inputs.py", "strategy.py")):
    """Identify the checked-out commit and the actual calculator source."""
    source = Path(__file__).resolve().parent
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source, stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        try:
            revision = (source / "_build_revision").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            revision = ""
        commit = revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None
    return {
        "git_commit": commit,
        "source_sha256": {name: hashlib.sha256((source / name).read_bytes()).hexdigest()
                          for name in files},
    }


def run_experiment(config_path):
    """Return portfolio results and the provenance needed to reproduce them."""
    config_path = Path(config_path)
    config = read_config(config_path)
    required = {"snapshot", "start", "end", "currency", "price_adjustment", "weights"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Experiment configuration must contain: {', '.join(sorted(required))}.")
    if set(config) - required - {"session_calendar"}:
        raise ValueError("Unexpected experiment configuration fields.")
    if config["price_adjustment"] != PRICE_ADJUSTMENT_POLICY:
        raise ValueError(f"Price adjustment must be {PRICE_ADJUSTMENT_POLICY}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    if any(not isinstance(config[key], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", config[key])
           for key in ("start", "end")):
        raise ValueError("Evaluation dates must use YYYY-MM-DD.")
    start, end = (pd.Timestamp(config[key]) for key in ("start", "end"))
    if start > end:
        raise ValueError("Evaluation start must be on or before the end.")
    if not isinstance(config["snapshot"], str) or not config["snapshot"].strip():
        raise ValueError("Snapshot must be a path to a local CSV file.")

    snapshot = (config_path.parent / config["snapshot"]).read_bytes()
    prices = read_snapshot(snapshot)
    returns = get_daily_returns(prices)
    if start <= prices.index[0] or end > prices.index[-1]:
        raise ValueError("Snapshot must include a closing price before start and cover the end date.")
    calendar = configured_session_calendar(config, config_path)
    prior_close = prices.index[prices.index.searchsorted(start) - 1]
    coverage = validate_session_coverage(prices.loc[prior_close:end].index, calendar, end=end)
    daily_returns = returns.loc[start:end]
    portfolio = calculate_portfolio_returns(daily_returns, config["weights"])
    volatility, sharpe, drawdown = calculate_metrics(portfolio)
    cumulative = calculate_cumulative(portfolio)
    return {
        "schema_version": 1,
        "experiment": config,
        "snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "session_coverage": coverage,
        "evaluation": {
            "first_return_date": portfolio.index[0].date().isoformat(),
            "last_return_date": portfolio.index[-1].date().isoformat(),
            "observations": len(portfolio),
        },
        "assumptions": {
            "rebalancing": "daily_to_target_weights",
            "long_only": True,
            "transaction_costs": 0,
            "annual_risk_free_rate": RISK_FREE_RATE,
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
        },
        "code": code_version(),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "pandas", "yfinance")},
        },
        "results": {
            "daily_returns": {date.date().isoformat(): value for date, value in portfolio.items()},
            "cumulative_return": cumulative.iloc[-1],
            "annualized_volatility": volatility,
            "sharpe_ratio": sharpe,
            "max_drawdown": drawdown,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to experiment JSON")
    args = parser.parse_args()
    try:
        print(json.dumps(run_experiment(args.config), indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
