"""Prepare private Yahoo Finance inputs for the dated research showcase."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import pandas as pd
import yfinance as yf

from src.data import get_daily_returns, load_data
from src.strategy import validate_sessions


REPOSITORY = Path(__file__).resolve().parents[1]
TICKERS = ["AAPL", "MSFT", "SPY", "JPM"]
NYSE_HOLIDAYS_2024 = [
    "2024-01-01", "2024-01-15", "2024-02-19", "2024-03-29", "2024-05-27",
    "2024-06-19", "2024-07-04", "2024-09-02", "2024-11-28", "2024-12-25",
]
STRESS_WINDOWS = [
    ("2007-10-09", "2009-03-10"),
    ("2020-02-19", "2020-03-24"),
    ("2022-01-03", "2022-10-13"),
]


def checked_sessions(table, start, end):
    expected = pd.bdate_range(start, end).difference(pd.DatetimeIndex(NYSE_HOLIDAYS_2024))
    validate_sessions(table.index)
    if not table.index.equals(expected):
        raise ValueError(f"Returned dates do not match the declared 2024 session calendar for {start} through {end}.")
    return expected


def prepare(directory):
    directory = directory.resolve()
    if directory == REPOSITORY or REPOSITORY in directory.parents:
        raise ValueError("Choose a new private data directory outside the repository.")
    directory.mkdir(parents=True, exist_ok=False)
    configs = REPOSITORY / "examples" / "market"
    for name in ("portfolio", "attribution", "stress", "factors", "reverse", "walk-forward"):
        config = configs / f"{name}.json"
        shutil.copyfile(config, directory / config.name)

    closes = load_data([*TICKERS, "XLK"], start="2024-01-01", end="2025-01-01")
    sessions = checked_sessions(closes, "2024-01-01", "2024-12-31")
    returns = get_daily_returns(closes)
    closes[TICKERS].to_csv(directory / "prices-2024.csv", index_label="Date")
    returns[TICKERS].to_csv(directory / "asset-returns-2024.csv", index_label="Date")
    pd.DataFrame({"MKT": returns["SPY"], "TECH_TILT": returns["XLK"] - returns["SPY"]}).to_csv(
        directory / "factor-observations-2024.csv", index_label="Date",
    )
    pd.Series(sessions, name="Date").to_csv(directory / "sessions-2024.csv", index=False)

    windows = [load_data(TICKERS, start=start, end=end) for start, end in STRESS_WINDOWS]
    for window in windows:
        get_daily_returns(window)
    stress = pd.concat(windows).sort_index()
    validate_sessions(stress.index)
    stress.to_csv(directory / "stress-prices.csv", index_label="Date")

    bars = yf.download(
        "SPY", start="2024-01-02", end="2024-03-15", interval="1d", auto_adjust=False,
        actions=True, progress=False, threads=False, multi_level_index=False, timeout=15,
    )
    checks = ["Open", "Close", "Dividends", "Stock Splits"]
    if bars.empty or not set(checks) <= set(bars.columns):
        raise ValueError("The provider did not return SPY bars with action columns.")
    sessions = checked_sessions(bars, "2024-01-02", "2024-03-14")
    if bars[checks].isna().any().any() or (bars[["Dividends", "Stock Splits"]] != 0).any().any():
        raise ValueError("SPY bars are incomplete or include a reported corporate action.")
    config = json.loads((directory / "walk-forward.json").read_text())
    development = bars.loc[bars.index < pd.Timestamp(config["holdout_start"]), ["Open", "Close"]]
    held = bars.loc[bars.index >= pd.Timestamp(config["holdout_start"]), ["Open", "Close"]]
    if len(held) != config["holdout_sessions"] or held.index[-1].date().isoformat() != config["holdout_end"]:
        raise ValueError("Holdout rows differ from the declared date range or length.")
    development.to_csv(directory / "spy-development.csv", index_label="Date")
    held.to_csv(directory / "spy-holdout.csv", index_label="Date")
    pd.Series(sessions, name="Date").to_csv(directory / "spy-sessions.csv", index=False)

    source_manifest = {
        "source": "Yahoo Finance via yfinance",
        "yfinance_version": yf.__version__,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "adjusted_closes": "Close with auto_adjust=True",
        "spy_bars": "Open and Close with auto_adjust=False; no returned dividend or split in the selected window",
        "sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted(directory.glob("*.csv"))},
    }
    (directory / "source-manifest.json").write_text(json.dumps(source_manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A new private directory outside the repository")
    args = parser.parse_args()
    try:
        prepare(args.directory)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Prepared private market inputs in {args.directory}")
