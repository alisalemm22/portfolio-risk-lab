"""Export portfolio risk tables and figures from a reproducible attribution report."""

from pathlib import Path

from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd


def _save_png(figure, path):
    with path.open("xb") as output:
        figure.savefig(output, format="png", dpi=140)


def _save_csv(frame, path, *, index=False):
    with path.open("x", encoding="utf-8", newline="") as output:
        frame.to_csv(output, index=index)


def _rolling_correlations(results):
    pairs = [(row["left"], row["right"]) for row in results["pairwise_correlations"]]
    values = [{
        (row["left"], row["right"]): row["correlation"]
        for row in window["pairwise_correlations"]
    } for window in results["rolling"]]
    return {
        f"{left} / {right}": [window[left, right] for window in values]
        for left, right in pairs
    }


def _write_tables(results, directory):
    tickers = [asset["ticker"] for asset in results["contributions"]]
    for name in ("covariance", "correlation"):
        matrix = pd.DataFrame.from_dict(results[name], orient="index").reindex(index=tickers, columns=tickers)
        matrix.index.name = "ticker"
        _save_csv(matrix, directory / f"{name}.csv", index=True)
    _save_csv(pd.DataFrame(results["contributions"]), directory / "contributions.csv")
    _save_csv(pd.DataFrame([results["concentration"]]), directory / "concentration.csv")
    flagged = {(row["left"], row["right"]) for row in results["highly_correlated_pairs"]}
    pairs = [{**row, "highly_correlated": (row["left"], row["right"]) in flagged}
             for row in results["pairwise_correlations"]]
    _save_csv(pd.DataFrame(pairs, columns=["left", "right", "correlation", "highly_correlated"]),
              directory / "pairwise_correlations.csv")
    rolling = pd.DataFrame([{key: window[key] for key in ("start", "end", "annualized_portfolio_volatility")}
                            for window in results["rolling"]])
    for pair, values in _rolling_correlations(results).items():
        rolling[pair] = values
    _save_csv(rolling, directory / "rolling_risk.csv")


def _contribution_chart(results, path):
    assets = results["contributions"]
    figure = Figure(figsize=(8, max(3, 0.55 * len(assets) + 1.5)), layout="constrained")
    axis = figure.subplots()
    values = [asset["percentage_contribution"] for asset in assets]
    positions = np.arange(len(assets))
    axis.barh(positions - 0.18, [asset["weight"] for asset in assets], height=0.34,
              color="#256482", label="Allocation weight")
    if all(value is None for value in values):
        axis.set_title("Allocation weights · risk shares undefined at zero volatility")
    else:
        axis.barh(positions + 0.18, values, height=0.34, color="#ad541f",
                  label="Signed share of portfolio volatility")
        axis.set_title("Allocation vs. contribution to portfolio volatility")
    axis.set_yticks(positions, [asset["ticker"] for asset in assets])
    axis.invert_yaxis()
    axis.axvline(0, color="#3b3b3b", linewidth=0.8)
    axis.xaxis.set_major_formatter(PercentFormatter(xmax=1))
    axis.legend(loc="best")
    _save_png(figure, path)


def _correlation_chart(results, path):
    tickers = [asset["ticker"] for asset in results["contributions"]]
    values = np.array([[results["correlation"][left][right] for right in tickers]
                       for left in tickers], dtype=float)
    side = max(5, 0.6 * len(tickers) + 2)
    figure = Figure(figsize=(side, side), layout="constrained")
    axis = figure.subplots()
    matrix = axis.imshow(values, cmap="RdBu", vmin=-1, vmax=1)
    axis.set_facecolor("#e0e0e0")
    axis.set_xticks(range(len(tickers)), tickers, rotation=35, ha="right")
    axis.set_yticks(range(len(tickers)), tickers)
    axis.set_title("Asset return correlations")
    if len(tickers) <= 12:
        for row, col in np.ndindex(values.shape):
            value = values[row, col]
            axis.text(col, row, f"{value:.2f}" if np.isfinite(value) else "—",
                      ha="center", va="center",
                      color="white" if abs(value) >= 0.67 else "#222222")
    figure.colorbar(matrix, ax=axis, label="Correlation", shrink=0.82)
    _save_png(figure, path)


def _rolling_chart(results, path):
    dates = pd.to_datetime([row["end"] for row in results["rolling"]])
    vols = [row["annualized_portfolio_volatility"] for row in results["rolling"]]
    figure = Figure(figsize=(9, 6.5), layout="constrained")
    volatility, correlations = figure.subplots(2, 1, sharex=True)
    volatility.plot(dates, vols, marker="o", markersize=3, color="#256482")
    volatility.set(title="Rolling portfolio volatility", ylabel="Annualized volatility")
    volatility.yaxis.set_major_formatter(PercentFormatter(xmax=1))
    padding = max(0.005, 0.05 * (max(vols) - min(vols)))
    volatility.set_ylim(max(0, min(vols) - padding), max(vols) + padding)
    pairs = _rolling_correlations(results)
    styles = ("-", "--", ":", "-.")
    for index, (pair, values) in enumerate(pairs.items()):
        correlations.plot(dates, np.array(values, dtype=float), marker="o", markersize=3,
                          linestyle=styles[index % len(styles)], label=pair)
    correlations.set(title="Rolling pairwise correlations", ylabel="Correlation",
                     xlabel="Window end date", ylim=(-1.05, 1.05))
    if any(value is not None for values in pairs.values() for value in values):
        correlations.legend(loc="best", fontsize="small", ncols=2)
    else:
        correlations.text(0.5, 0.5, "No defined pairwise correlations", ha="center", va="center",
                          transform=correlations.transAxes)
    if len(dates) <= 8:
        correlations.set_xticks(dates, [date.date().isoformat() for date in dates])
    else:
        locator = AutoDateLocator()
        correlations.xaxis.set_major_locator(locator)
        correlations.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    _save_png(figure, path)


def _concentration_chart(results, path):
    concentration = results["concentration"]
    rows = [
        ("Largest asset weight", f"{concentration['largest_weight']:.2%}"),
        ("Top three asset weights", f"{concentration['top_three_weight']:.2%}"),
        ("Herfindahl–Hirschman index", f"{concentration['hhi']:.4f}"),
        ("Effective holdings", f"{concentration['effective_holdings']:.2f}"),
    ]
    figure = Figure(figsize=(6, 2.4), layout="constrained")
    axis = figure.subplots()
    axis.set_axis_off()
    axis.set_title("Portfolio weight concentration", pad=12)
    table = axis.table(cellText=rows, colLabels=("Metric", "Value"), cellLoc="left",
                       colLoc="left", colWidths=(0.67, 0.33), loc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(11)
    table.scale(1, 1.5)
    for (row, _), cell in table.get_celld().items():
        cell.set_edgecolor("white")
        cell.set_facecolor("#dce9ef" if row == 0 else "#f0f3f5")
        if row == 0:
            cell.set_text_props(weight="bold")
    _save_png(figure, path)


def write_attribution_artifacts(report, directory):
    """Export full sample tables and windowed risk figures."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    results = report["results"]
    _write_tables(results, directory)
    _contribution_chart(results, directory / "contributions.png")
    _correlation_chart(results, directory / "correlation_matrix.png")
    _rolling_chart(results, directory / "rolling_risk.png")
    _concentration_chart(results, directory / "concentration_table.png")
