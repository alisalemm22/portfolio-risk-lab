"""Export historical scenario account tables and comparison figures."""

from pathlib import Path

from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter, StrMethodFormatter
import numpy as np
import pandas as pd


POLICY_LABELS = {"buy_and_hold": "Buy and hold", "daily_rebalanced": "Daily rebalanced"}
POLICY_COLORS = {"buy_and_hold": "#255f85", "daily_rebalanced": "#ad541f"}


def _table_rows(report):
    summary, equity, assets = [], [], []
    for scenario in report["results"]:
        for run in scenario["runs"]:
            metadata = {
                "scenario": scenario["name"],
                "exposure_as_of": run["exposure_as_of"],
                "initial_price_date": run["initial_price_date"],
                "first_return_date": run["first_return_date"],
                "last_return_date": run["last_return_date"],
                "observations": run["observations"],
                "policy": run["policy"],
                "currency": report["experiment"]["currency"],
            }
            for account_name in ("portfolio", "benchmark"):
                account = run[account_name]
                if account is None:
                    continue
                account_metadata = {**metadata, "account": account_name}
                summary.append(account_metadata | {
                    key: value for key, value in account.items()
                    if key not in ("asset_pnl", "largest_loss_contributors", "ending_weights", "daily")
                })
                equity.extend(account_metadata | row for row in account["daily"])
                losses = {row["ticker"]: i for i, row in enumerate(account["largest_loss_contributors"], start=1)}
                for ticker, pnl in account["asset_pnl"].items():
                    assets.append(account_metadata | {
                        "ticker": ticker,
                        "pnl": pnl,
                        "loss_rank": losses.get(ticker),
                        "ending_weight": account["ending_weights"][ticker],
                    })
    return {
        "scenario_summary.csv": summary,
        "scenario_equity.csv": equity,
        "scenario_asset_pnl.csv": assets,
    }


def _scenario_figure(scenario, experiment, path):
    runs = scenario["runs"]
    tickers = list(runs[0]["portfolio"]["asset_pnl"])
    figure = Figure(figsize=(9, 7.4 + max(0, (len(tickers) - 4) * 0.22)), layout="constrained")
    layout = figure.add_gridspec(3, 1, height_ratios=[1.15, 1, 1])
    equity = figure.add_subplot(layout[0])
    drawdown = figure.add_subplot(layout[1], sharex=equity)
    pnl = figure.add_subplot(layout[2])
    figure.suptitle(scenario["name"])
    history = [
        (POLICY_LABELS[run["policy"]], POLICY_COLORS[run["policy"]], "-", run["portfolio"])
        for run in runs
    ]
    if runs[0]["benchmark"] is not None:
        history.append((f"Benchmark ({experiment['benchmark']})", "#257461", "--", runs[0]["benchmark"]))
    for label, color, style, account in history:
        dates = pd.to_datetime([row["date"] for row in account["daily"]])
        equity.plot(dates, [row["equity"] for row in account["daily"]],
                    linestyle=style, color=color, label=label)
        drawdown.plot(dates, [row["drawdown"] for row in account["daily"]],
                       linestyle=style, color=color)
    equity.set(title="Closing equity", ylabel=experiment["currency"])
    equity.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    equity.legend()
    equity.tick_params(labelbottom=False)
    drawdown.set(title="Drawdown from prior peak", ylabel="Drawdown", xlabel="Session date")
    drawdown.yaxis.set_major_formatter(PercentFormatter(xmax=1))
    if len(dates) <= 8:
        drawdown.set_xticks(dates, [day.date().isoformat() for day in dates])
    else:
        locator = AutoDateLocator()
        drawdown.xaxis.set_major_locator(locator)
        drawdown.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    for axis in (equity, drawdown):
        axis.grid(axis="y", color="#d8d8d8", linewidth=0.6)
        axis.set_axisbelow(True)

    positions = np.arange(len(tickers))
    height = 0.7 / len(runs)
    for index, run in enumerate(runs):
        policy = run["policy"]
        values = [run["portfolio"]["asset_pnl"][ticker] for ticker in tickers]
        pnl.barh(positions + height * (index - (len(runs) - 1) / 2), values,
                 height=height, label=POLICY_LABELS[policy], color=POLICY_COLORS[policy])
    pnl.set(title="Portfolio P&L by asset", xlabel=experiment["currency"])
    pnl.set_yticks(positions, tickers)
    pnl.invert_yaxis()
    pnl.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    pnl.axvline(0, color="#3b3b3b", linewidth=0.8)
    with path.open("xb") as output:
        figure.savefig(output, format="png", dpi=140)


def write_stress_artifacts(report, directory):
    """Export one plot per scenario and CSVs covering all scenario accounts."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for filename, rows in _table_rows(report).items():
        with (directory / filename).open("x", encoding="utf-8", newline="") as output:
            pd.DataFrame(rows).to_csv(output, index=False)
    for index, scenario in enumerate(report["results"], start=1):
        _scenario_figure(scenario, report["experiment"], directory / f"scenario_{index:02d}.png")
