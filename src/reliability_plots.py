"""Write reviewable figures and training candidates from a development report."""

from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd


def _save_png(figure, path):
    with path.open("xb") as output:
        figure.savefig(output, format="png", dpi=140)


def _training_outputs(report, directory):
    objective = report["experiment"]["objective"]
    fits = [(f"Fold {number}", fold) for number, fold in enumerate(report["folds"], start=1)]
    fits.append(("Final development fit", report["frozen"]))
    short_windows = sorted({pair["short_window"] for pair in report["grid"]})
    long_windows = sorted({pair["long_window"] for pair in report["grid"]})
    scores, rows = [], []
    for title, fit in fits:
        by_pair = {
            (candidate["parameters"]["short_window"], candidate["parameters"]["long_window"]):
            candidate["metrics"][objective]
            for candidate in fit["candidates"]
        }
        scores.extend(score for score in by_pair.values() if score is not None)
        for candidate in fit["candidates"]:
            rows.append({
                "fit": title,
                "training_start": fit["training"]["start"],
                "training_end": fit["training"]["end"],
                "training_sessions": fit["training"]["sessions"],
                "selected": candidate["parameters"] == fit["selected"]["parameters"],
                **candidate["parameters"],
                **candidate["metrics"],
            })
    with (directory / "training_candidates.csv").open("x", encoding="utf-8", newline="") as file:
        pd.DataFrame(rows).to_csv(file, index=False)

    low, high = min(scores), max(scores)
    if low == high:
        padding = max(abs(high) * 0.05, 0.01)
        low, high = low - padding, high + padding
    columns = 2 if len(fits) <= 4 else 3
    figure = Figure(figsize=(4 * columns, 3.5 * ((len(fits) + columns - 1) // columns) + 1),
                    layout="constrained")
    figure.suptitle("Parameter sensitivity on training windows")
    axes = figure.subplots((len(fits) + columns - 1) // columns, columns, squeeze=False).ravel()
    for axis, (title, fit) in zip(axes, fits):
        scores = np.full((len(short_windows), len(long_windows)), np.nan)
        for candidate in fit["candidates"]:
            score = candidate["metrics"][objective]
            if score is not None:
                short, long = candidate["parameters"]["short_window"], candidate["parameters"]["long_window"]
                scores[short_windows.index(short), long_windows.index(long)] = score
        selected = fit["selected"]["parameters"]
        row, col = short_windows.index(selected["short_window"]), long_windows.index(selected["long_window"])
        image = axis.imshow(scores, vmin=low, vmax=high, cmap="viridis")
        axis.set_facecolor("#e0e0e0")
        axis.add_patch(Rectangle((col - 0.5, row - 0.5), 1, 1, fill=False,
                                 edgecolor="white", linewidth=2.8))
        axis.set_xticks(range(len(long_windows)), long_windows)
        axis.set_yticks(range(len(short_windows)), short_windows)
        axis.set(xlabel="Long window (sessions)", ylabel="Short window (sessions)", title=title)
    for axis in axes[len(fits):]:
        axis.set_visible(False)
    label = "Training net return" if objective == "net_return" else "Training Sharpe ratio"
    formatter = PercentFormatter(xmax=1) if objective == "net_return" else None
    figure.colorbar(image, ax=list(axes[:len(fits)]), label=label, format=formatter, shrink=0.8)
    _save_png(figure, directory / "training_sensitivity.png")


def _fold_comparison(report, directory):
    folds = report["folds"]
    figure = Figure(figsize=(max(7, 1.6 * len(folds)), 6.5), layout="constrained")
    returns, deterioration = figure.subplots(2, 1, sharex=True)
    positions = np.arange(len(folds))
    labels = [f"Fold {number}\n{fold['evaluation']['start']}"
              for number, fold in enumerate(folds, start=1)]
    returns.bar(positions - 0.18, [fold["strategy"]["net_return"] for fold in folds],
                width=0.36, label="Selected strategy", color="#255f85")
    returns.bar(positions + 0.18, [fold["benchmark"]["net_return"] for fold in folds],
                width=0.36, label="Buy and hold", color="#bc6c25")
    returns.set(ylabel="Net return", title="Walk-forward evaluation")
    returns.legend()

    diagnostics = [fold["deterioration"] for fold in folds]
    deterioration.bar(positions - 0.18, [row["training_excess_growth_per_session"] for row in diagnostics],
                      width=0.36, label="Training", color="#5a6a7e")
    deterioration.bar(positions + 0.18, [row["evaluation_excess_growth_per_session"] for row in diagnostics],
                      width=0.36, label="Evaluation", color="#268176")
    deterioration.set(ylabel="Excess growth per session", xlabel="Fold and first evaluation session")
    deterioration.set_xticks(positions, labels)
    deterioration.legend()
    for axis in (returns, deterioration):
        axis.axhline(0, linewidth=0.8, color="#292929")
        axis.yaxis.set_major_formatter(PercentFormatter(xmax=1))
    _save_png(figure, directory / "fold_comparison.png")


def write_development_figures(report, directory):
    """Export training-only sweeps and selected evaluation results."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    _training_outputs(report, directory)
    _fold_comparison(report, directory)
