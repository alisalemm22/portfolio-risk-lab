"""Run an offline strategy and buy-and-hold comparison from a local snapshot."""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re

from .backtest import DEFAULT_STARTING_CAPITAL, run_backtest
from .portfolio import RISK_FREE_RATE, TRADING_DAYS_PER_YEAR
from .research import code_version, read_snapshot
from .research_inputs import configured_session_calendar, read_config, validate_session_coverage
from .strategy import DEFAULT_LONG_WINDOW, DEFAULT_SHORT_WINDOW

PRICE_BASIS = "unadjusted_no_corporate_actions"
EXECUTION_DEFAULTS = {
    "short_window": DEFAULT_SHORT_WINDOW,
    "long_window": DEFAULT_LONG_WINDOW,
    "starting_capital": DEFAULT_STARTING_CAPITAL,
    "fee_bps": 0,
    "slippage_bps": 0,
    "start": None,
    "end": None,
}


def dated_records(frame):
    """Serialize a session-indexed table with ISO dates and JSON nulls."""
    records = frame.astype(object).where(frame.notna(), None).to_dict(orient="records")
    return [{"date": date.date().isoformat(), **row} for date, row in zip(frame.index, records)]


def account_record(account):
    trades = account.trades.to_dict(orient="records")
    for trade in trades:
        for field in ("signal_date", "execution_date"):
            trade[field] = trade[field].date().isoformat()
    return {
        "metrics": account.metrics,
        "daily": dated_records(account.daily),
        "trades": trades,
    }


def run_strategy_experiment(config_path):
    """Run the same snapshot through the strategy and benchmark and record provenance."""
    config_path = Path(config_path)
    config = read_config(config_path)
    required = {"snapshot", "ticker", "currency", "price_basis"}
    if not isinstance(config, dict) or not required <= config.keys():
        raise ValueError(f"Experiment configuration requires: {', '.join(sorted(required))}.")
    unknown = config.keys() - required - EXECUTION_DEFAULTS.keys() - {"session_calendar"}
    if unknown:
        raise ValueError(f"Unknown strategy configuration fields: {', '.join(sorted(unknown))}.")
    if config["price_basis"] != PRICE_BASIS:
        raise ValueError(f"Price basis must be {PRICE_BASIS}.")
    if not isinstance(config["currency"], str) or not re.fullmatch("[A-Z]{3}", config["currency"]):
        raise ValueError("Currency must be a three-letter uppercase currency code.")
    for key in ("snapshot", "ticker"):
        if not isinstance(config[key], str) or not config[key].strip():
            raise ValueError(f"{key.capitalize()} must be a nonempty string.")
    settings = {key: config.get(key, default) for key, default in EXECUTION_DEFAULTS.items()}
    for key in ("start", "end"):
        value = settings[key]
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
            raise ValueError("Evaluation dates must use YYYY-MM-DD.")

    snapshot = (config_path.parent / config["snapshot"]).read_bytes()
    bars = read_snapshot(snapshot)
    if set(bars.columns) != {"Open", "Close"}:
        raise ValueError("Strategy snapshot must have Date, Open, and Close columns.")
    result = run_backtest(bars, **settings)
    dates = result.strategy.daily.index
    calendar = configured_session_calendar(config, config_path)
    coverage = validate_session_coverage(result.signals.index, calendar, end=settings["end"])
    return {
        "schema_version": 1,
        "experiment": config | settings,
        "snapshot_sha256": hashlib.sha256(snapshot).hexdigest(),
        "session_coverage": coverage,
        "evaluation": {
            "first_session": dates[0].date().isoformat(),
            "last_session": dates[-1].date().isoformat(),
            "observations": len(dates),
        },
        "assumptions": {
            "signal_time": "session_close",
            "execution_time": "next_available_open",
            "missing_open": "hold_position_and_use_latest_close_target",
            "position": "long_only_fractional_shares_or_cash",
            "final_position": "marked_at_final_close",
            "annual_risk_free_rate": RISK_FREE_RATE,
            "trading_days_per_year": TRADING_DAYS_PER_YEAR,
        },
        "code": code_version((
            "backtest.py", "data.py", "portfolio.py", "research.py", "strategy.py",
            "strategy_research.py", "research_inputs.py",
        )),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "pandas", "yfinance")},
        },
        "signals": dated_records(result.signals),
        "strategy": account_record(result.strategy),
        "benchmark": account_record(result.benchmark),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to strategy experiment JSON")
    args = parser.parse_args()
    try:
        report = run_strategy_experiment(args.config)
        print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
