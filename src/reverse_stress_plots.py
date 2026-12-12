"""Export reverse stress results as tables and figures."""

import csv
import json
import math
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter, StrMethodFormatter


_METHODS = (("constrained", "solution"), ("unconstrained_reference", "unconstrained"))
_COLORS = ("#1a607c", "#ba6638", "#408365", "#8056a0", "#b38a29", "#436ac4")


def _write_csv(directory, filename, columns, rows):
    with (directory / filename).open("x", encoding="utf-8", newline="") as output:
        table = csv.writer(output)
        table.writerow(columns)
        table.writerows(rows)


def _write_tables(results, currency, directory):
    losses, shocks, assets, factors = [], [], [], []
    for variant in results["variants"]:
        for outcome in variant["outcomes"]:
            settings = [variant["name"], variant["kind"], variant["estimation_window"],
                        outcome["covariance_assumption"], outcome["target_loss_fraction"], currency]
            for method, key in _METHODS:
                solution = outcome[key]
                # Unconstrained outputs are analytical references and have no solver status.
                status = (outcome["status"] if method == "constrained"
                          else "reference" if solution is not None else "unavailable")
                common = [*settings, method]
                losses.append([
                    *common, status, outcome.get("reason") if method == "constrained" else None,
                    outcome["target_loss_amount"],
                    outcome["maximum_loss_fraction"], outcome["maximum_loss_amount"],
                    *[solution[field] if solution else None for field in (
                        "achieved_loss_fraction", "achieved_loss_amount", "magnitude", "objective_value",
                    )],
                    solution["forward"]["ending_value"] if solution else None,
                    json.dumps(outcome["binding_constraints"]) if method == "constrained" else None,
                    json.dumps(outcome["constraint_violations"], sort_keys=True) if method == "constrained" else None,
                    json.dumps(solution["forward"]["domain_flags"], sort_keys=True) if solution else None,
                ])
                if solution is None:
                    continue
                for factor, shock in solution["factor_shocks"].items():
                    shocks.append([
                        *common, factor, shock["value"], shock["unit"], solution["standardized_shocks"][factor],
                    ])
                assets.extend([*common, ticker, pnl] for ticker, pnl in solution["forward"]["asset_pnl"].items())
                factors.extend([*common, factor, pnl] for factor, pnl in solution["forward"]["factor_pnl"].items())
    columns = ["variant", "variant_kind", "estimation_window", "covariance_assumption",
               "target_loss_fraction", "currency", "method"]
    _write_csv(directory, "target_vs_achieved.csv", [*columns, "status", "reason", "target_loss_amount",
               "maximum_constrained_loss_fraction", "maximum_constrained_loss_amount",
               "achieved_loss_fraction", "achieved_loss_amount", "magnitude", "objective_value",
               "ending_value", "binding_constraints", "constraint_violations", "domain_flags"], losses)
    _write_csv(directory, "optimized_factor_shocks.csv",
               [*columns, "factor", "shock", "unit", "standardized_shock"], shocks)
    _write_csv(directory, "asset_pnl.csv", [*columns, "ticker", "pnl"], assets)
    _write_csv(directory, "factor_pnl.csv", [*columns, "factor", "pnl"], factors)
    comparisons = results["sensitivity"]
    fields = ["variant", "target_loss_fraction", "status_change",
              "largest_shock_change_in_primary_standard_deviations", "material_change"]
    extra = sorted({key for row in comparisons for key in row} - set(fields))
    fields.extend(extra)
    def comparison_values(row):
        for field in fields:
            value = row.get(field)
            yield json.dumps(value, sort_keys=True) if isinstance(value, dict) else value

    _write_csv(directory, "model_sensitivity.csv", fields, map(comparison_values, comparisons))


def _save(figure, directory, name):
    with (directory / name).open("xb") as output:
        figure.savefig(output, format="png", dpi=145)


def _style_axis(axis, target_values):
    unique_targets = sorted(set(target_values))
    if len(unique_targets) <= 8:
        axis.set_xticks(unique_targets)
    axis.xaxis.set_major_formatter(PercentFormatter(xmax=1))
    axis.grid(axis="y", color="#dbe1e5", linewidth=0.65)
    axis.spines[["top", "right"]].set_visible(False)
    axis.set_axisbelow(True)


def _status_marks(axis, outcomes):
    for status, label, marker, color, height in (
        ("infeasible", "Infeasible", "x", "#ad4128", 0.055),
        ("solver_failure", "Solver failure", "D", "#ad4128", 0.11),
    ):
        failed = [row["target_loss_fraction"] for row in outcomes if row["status"] == status]
        if failed:
            axis.plot(failed, [height] * len(failed), linestyle="none", color=color, marker=marker,
                      transform=axis.get_xaxis_transform(), label=label, zorder=5)


def _paths(outcomes, key):
    return [row[key]["magnitude"] if row[key] is not None else math.nan for row in outcomes]


def _frontier(primary, directory):
    outcomes = sorted(primary["outcomes"], key=lambda row: row["target_loss_fraction"])
    targets = [row["target_loss_fraction"] for row in outcomes]
    figure = Figure(figsize=(8, 4.7), layout="constrained")
    axis = figure.subplots()
    axis.plot(targets, _paths(outcomes, "solution"), color=_COLORS[0], marker="o", label="Constrained")
    axis.plot(targets, _paths(outcomes, "unconstrained"), color="#657381", linestyle="--",
              marker="o", markersize=3, label="Analytical reference")
    _status_marks(axis, outcomes)
    _style_axis(axis, targets)
    axis.set(title="Portfolio vulnerability frontier", xlabel="Target loss",
             ylabel="Covariance-adjusted shock magnitude", ylim=(0, None))
    axis.legend(loc="best")
    _save(figure, directory, "vulnerability_frontier.png")


def _factor_shocks(primary, units, directory):
    outcomes = sorted(primary["outcomes"], key=lambda row: row["target_loss_fraction"])
    targets = [row["target_loss_fraction"] for row in outcomes]
    figure = Figure(figsize=(8, max(3.5, 1.85 * len(units) + 1.25)), layout="constrained")
    axes = figure.subplots(len(units), 1, sharex=True, squeeze=False).ravel()
    figure.suptitle("Constrained factor shocks by loss target")
    for axis, (factor, unit) in zip(axes, units.items(), strict=True):
        values = [row["solution"]["factor_shocks"][factor]["value"] if row["solution"] else math.nan
                  for row in outcomes]
        axis.plot(targets, values, marker="o", color=_COLORS[0])
        axis.axhline(0, color="#788592", linewidth=0.8)
        axis.set_title(factor, loc="left")
        axis.set_ylabel("Basis points" if unit == "basis_points_change" else "Shock return")
        if unit == "decimal_return":
            axis.yaxis.set_major_formatter(PercentFormatter(xmax=1))
        if all(math.isnan(value) for value in values):
            axis.text(0.5, 0.65, "No validated solutions", ha="center", transform=axis.transAxes)
        _style_axis(axis, targets)
    axes[-1].set_xlabel("Target loss")
    _save(figure, directory, "optimized_factor_shocks.png")


def _pnl_contributions(primary, currency, directory):
    outcomes = sorted(primary["outcomes"], key=lambda row: row["target_loss_fraction"])
    targets = [row["target_loss_fraction"] for row in outcomes]
    first = next((row["solution"] for row in outcomes if row["solution"] is not None), None)
    figure = Figure(figsize=(8, 6.6), layout="constrained")
    axes = figure.subplots(2, 1, sharex=True)
    figure.suptitle("P&L contributions to constrained stress")
    for axis, key, title in zip(axes, ("asset_pnl", "factor_pnl"), ("Assets", "Factors"), strict=True):
        if first is None:
            axis.text(0.5, 0.6, "No validated solutions", ha="center", transform=axis.transAxes)
        else:
            for index, name in enumerate(first["forward"][key]):
                values = [row["solution"]["forward"][key][name] if row["solution"] else math.nan
                          for row in outcomes]
                axis.plot(targets, values, marker="o", label=name, color=_COLORS[index % len(_COLORS)])
            axis.legend()
        axis.axhline(0, color="#788592", linewidth=0.8)
        axis.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        axis.set(title=title, ylabel=f"P&L ({currency})")
        _style_axis(axis, targets)
    axes[-1].set_xlabel("Target loss")
    _save(figure, directory, "pnl_contributions.png")


def _sensitivity(variants, comparisons, material_threshold, directory):
    figure = Figure(figsize=(8, 6.6), layout="constrained")
    magnitudes, changes = figure.subplots(2, 1, sharex=True)
    figure.suptitle("Reverse stress model sensitivity")
    targets = [row["target_loss_fraction"] for row in variants[0]["outcomes"]]
    for index, variant in enumerate(variants):
        color = _COLORS[index % len(_COLORS)]
        outcomes = sorted(variant["outcomes"], key=lambda row: row["target_loss_fraction"])
        magnitudes.plot(
            [row["target_loss_fraction"] for row in outcomes], _paths(outcomes, "solution"),
            marker="o", markersize=4, color=color, label=variant["name"],
        )
        statuses = sorted((row for row in comparisons if row["variant"] == variant["name"]),
                          key=lambda row: row["target_loss_fraction"])
        if statuses:
            changes.plot(
                [row["target_loss_fraction"] for row in statuses],
                [row["largest_shock_change_in_primary_standard_deviations"]
                 if row["largest_shock_change_in_primary_standard_deviations"] is not None else math.nan
                 for row in statuses],
                marker="o", markersize=4, color=color,
            )
    status_changes = sorted({row["target_loss_fraction"] for row in comparisons if row["status_change"]})
    if status_changes:
        changes.plot(status_changes, [0.09] * len(status_changes), transform=changes.get_xaxis_transform(),
                     linestyle="none", marker="x", color="#ad4128", label="Solution status changed")
    changes.axhline(material_threshold, color="#7b8690", linestyle=":", linewidth=1.2,
                    label="Material-change threshold")
    changes.legend(loc="best")
    magnitudes.legend()
    magnitudes.set(ylabel="Covariance-adjusted magnitude", ylim=(0, None))
    changes.set(ylabel="Largest factor shock change\n(primary standard deviations)",
                xlabel="Target loss", ylim=(0, None))
    for axis in (magnitudes, changes):
        _style_axis(axis, targets)
    _save(figure, directory, "model_sensitivity.png")


def write_reverse_artifacts(report, directory):
    """Write CSV comparisons and PNG figures without overwriting prior reports."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    results = report["results"]
    variants = results["variants"]
    currency = report["experiment"]["currency"]
    _write_tables(results, currency, directory)
    _frontier(variants[0], directory)
    _factor_shocks(variants[0], results["model"]["factor_units"], directory)
    _pnl_contributions(variants[0], currency, directory)
    _sensitivity(variants, results["sensitivity"],
                 report["assumptions"]["material_shock_change_in_primary_standard_deviations"], directory)
