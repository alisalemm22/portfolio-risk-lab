"""Export factor-model diagnostics, scenario tables, and the correlation heatmap."""

import csv
import json
from pathlib import Path

from matplotlib.figure import Figure
import numpy as np


def _write_csv(directory, name, columns, rows):
    with (directory / f"{name}.csv").open("x", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerows(rows)


def _write_model_tables(model, directory):
    factors = list(model["factor_units"])
    assets = model["asset_models"]
    _write_csv(directory, "asset_factor_sensitivity", ["ticker", *[f"beta:{factor}" for factor in factors]], (
        [ticker, *[asset["betas"][factor] for factor in factors]]
        for ticker, asset in assets.items()
    ))
    _write_csv(directory, "portfolio_factor_exposures", ["factor", "unit", "beta"], (
        [factor, model["factor_units"][factor], model["portfolio_betas"][factor]]
        for factor in factors
    ))
    regression_fields = ["intercept", "r_squared", "adjusted_r_squared", "residual_volatility"]
    uncertainty_fields = ["intercept_standard_error", *[f"standard_error:{factor}" for factor in factors]]
    _write_csv(directory, "regression_diagnostics", ["ticker", *regression_fields, *uncertainty_fields], (
        [ticker, *[asset[field] for field in regression_fields],
         asset["coefficient_standard_errors"]["intercept"],
         *[asset["coefficient_standard_errors"]["betas"][factor] for factor in factors]]
        for ticker, asset in assets.items()
    ))
    diagnostics = model["diagnostics"]
    estimation = model["estimation"]
    sample_fields = ["start", "end", "observations", "residual_degrees_of_freedom"]
    diagnostic_fields = ["condition_number", "rank", "factor_rank", "design_columns",
                         "high_multicollinearity"]
    _write_csv(directory, "factor_diagnostics", [
        "factor", "unit", "observed_min", "observed_max", "variance_inflation_factor",
        *diagnostic_fields, *sample_fields,
    ], (
        [factor, model["factor_units"][factor], model["factor_observed_ranges"][factor]["min"],
         model["factor_observed_ranges"][factor]["max"], diagnostics["variance_inflation_factors"][factor],
         *[diagnostics[field] for field in diagnostic_fields],
         *[estimation[field] for field in sample_fields]]
        for factor in factors
    ))
    for name in ("factor_covariance", "factor_correlation"):
        _write_csv(directory, name, ["factor", *[f"factor:{factor}" for factor in factors]], (
            [factor, *[model[name][factor][other] for other in factors]]
            for factor in factors
        ))


def _write_scenario_tables(scenarios, directory):
    summary_fields = ["name", "portfolio_return_impact", "pnl", "ending_value"]
    _write_csv(directory, "scenario_summary", ["scenario", *summary_fields[1:], "domain_flags"], (
        [*[scenario[field] for field in summary_fields], json.dumps(scenario["domain_flags"], sort_keys=True)]
        for scenario in scenarios
    ))
    _write_csv(directory, "scenario_factor_pnl", ["scenario", "factor", "shock", "unit", "pnl"], (
        [scenario["name"], factor, scenario["shocks"][factor]["value"],
         scenario["shocks"][factor]["unit"], pnl]
        for scenario in scenarios for factor, pnl in scenario["factor_pnl"].items()
    ))
    _write_csv(directory, "scenario_asset_pnl", ["scenario", "ticker", "return_impact", "pnl"], (
        [scenario["name"], asset, scenario["asset_return_impacts"][asset], pnl]
        for scenario in scenarios for asset, pnl in scenario["asset_pnl"].items()
    ))


def _write_sensitivity_tables(sensitivity, factor_units, directory):
    windows = sensitivity["windows"]
    stability = sensitivity["portfolio_beta_stability"]
    stability_fields = ["min_beta", "max_beta", "relative_range", "sign_reversal", "unstable"]
    _write_csv(directory, "estimation_window_sensitivity", [
        "estimation_window", "factor", "unit", "portfolio_beta", *stability_fields,
    ], (
        [window["estimation_window"], factor, factor_units[factor], beta,
         *[stability[factor][field] for field in stability_fields]]
        for window in windows for factor, beta in window["portfolio_betas"].items()
    ))
    _write_csv(directory, "estimation_window_scenario_pnl", [
        "estimation_window", "scenario", "portfolio_return_impact", "pnl",
    ], (
        [window["estimation_window"], scenario["name"], scenario["portfolio_return_impact"],
         scenario["pnl"]]
        for window in windows for scenario in window["scenario_impacts"]
    ))


def _write_heatmap(model, directory):
    factors = list(model["factor_units"])
    values = np.array([[model["factor_correlation"][left][right] for right in factors]
                       for left in factors], dtype=float)
    side = max(5, 0.6 * len(factors) + 2.5)
    figure = Figure(figsize=(side, side), layout="constrained")
    axis = figure.subplots()
    matrix = axis.imshow(values, cmap="RdBu", vmin=-1, vmax=1)
    axis.set_facecolor("#e0e0e0")
    axis.set_xticks(range(len(factors)), factors, rotation=35, ha="right")
    axis.set_yticks(range(len(factors)), factors)
    axis.set_title("Factor correlations")
    if len(factors) <= 12:
        for row, col in np.ndindex(values.shape):
            value = values[row, col]
            axis.text(col, row, f"{value:.2f}" if np.isfinite(value) else "—",
                      ha="center", va="center", color="white" if abs(value) >= 0.60 else "#222222")
    figure.colorbar(matrix, ax=axis, label="Correlation", shrink=0.82)
    with (directory / "factor_correlation.png").open("xb") as output:
        figure.savefig(output, format="png", dpi=140)


def write_factor_artifacts(report, directory):
    """Write model and scenario CSVs and a factor correlation PNG."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    results = report["results"]
    model = results["model"]
    _write_model_tables(model, directory)
    _write_scenario_tables(results["scenarios"], directory)
    _write_sensitivity_tables(results["sensitivity"], model["factor_units"], directory)
    _write_heatmap(model, directory)
