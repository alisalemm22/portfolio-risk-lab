"""Export ETF look-through tables and charts without hiding missing exposure."""

from collections import Counter
import csv
import json
from pathlib import Path

from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np


_BLUE = "#255f85"
_GREEN = "#247c72"
_ORANGE = "#b46831"
_GRAY = "#d8e0e5"
_ISSUER_LIMIT = 12


def _csv_value(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, allow_nan=False)
    return value


def _write_csv(directory, name, fields, rows):
    with (directory / name).open("x", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows([_csv_value(row.get(field)) for field in fields] for row in rows)


def _write_exposure_tables(exposure, directory):
    _write_csv(directory, "coverage.csv",
               ["as_of", "point_in_time", "identified_equity", "non_equity", "unresolved", "total"],
               [{"as_of": exposure["as_of"], "point_in_time": exposure["point_in_time"], **exposure["coverage"]}])
    _write_csv(directory, "positions.csv", ["security_id", "ticker", "weight"], exposure["positions"])
    _write_csv(directory, "fund_coverage.csv",
               ["fund_id", "ticker", "portfolio_weight", "identified_equity", "non_equity", "unresolved",
                "status", "snapshots"],
               exposure["fund_coverage"])
    _write_csv(directory, "fund_snapshots.csv",
               ["portfolio_fund_id", "fund_id", "ticker", "effective_date", "publication_date",
                "source", "provenance", "age_days", "status"], (
                   {"portfolio_fund_id": fund["fund_id"], **snapshot}
                   for fund in exposure["fund_coverage"] for snapshot in fund["snapshots"]
               ))
    _write_csv(directory, "unresolved_exposure.csv", ["fund_id", "reason", "weight", "path"], exposure["unresolved"])
    _write_csv(directory, "non_equity.csv", ["security_type", "weight"], exposure["non_equity"])
    _write_csv(directory, "issuers.csv",
               ["issuer_id", "issuer_name", "sector", "industry", "direct", "indirect", "total"],
               exposure["issuers"])
    _write_csv(directory, "issuer_fund_contributions.csv", ["issuer_id", "fund_id", "weight"], (
        {"issuer_id": issuer["issuer_id"], "fund_id": fund_id, "weight": weight}
        for issuer in exposure["issuers"] for fund_id, weight in issuer["fund_contributions"].items()
    ))
    for category, label in (("sectors", "sector"), ("industries", "industry")):
        _write_csv(directory, f"{category}.csv", [label, "weight"],
                   ({label: name, "weight": weight} for name, weight in exposure[category].items()))
    _write_csv(directory, "concentration.csv",
               ["level", "largest", "top_five", "top_ten", "hhi", "effective_holdings", "status"],
               [{"level": level, **exposure[f"{level}_concentration"]} for level in ("ticker", "issuer")])


def _write_overlap_tables(exposure, directory):
    pairs = exposure["fund_overlap"]
    _write_csv(directory, "fund_overlap.csv", ["left", "right", "overlap", "status"], pairs)
    _write_csv(directory, "fund_overlap_issuers.csv",
               ["left", "right", "rank", "issuer_id", "left_weight", "right_weight", "shared_weight",
                "combined_portfolio_exposure", "total_portfolio_exposure"], (
                   {"left": pair["left"], "right": pair["right"], "rank": rank, **issuer}
                   for pair in pairs for rank, issuer in enumerate(
                       sorted(pair["shared_issuers"], key=lambda item: (-item["shared_weight"], item["issuer_id"])),
                       start=1,
                   )
               ))
    for name in ("overlap_matrix", "overlap_status_matrix"):
        matrix = exposure[name]
        _write_csv(directory, f"{name}.csv", ["fund_id", *matrix],
                   ({"fund_id": fund_id, **values} for fund_id, values in matrix.items()))
    _write_csv(directory, "direct_fund_overlap.csv",
               ["fund_id", "issuer_id", "direct", "indirect", "total", "total_portfolio_exposure"],
               exposure["direct_fund_overlap"])


def _write_scenario_tables(scenarios, currency, directory):
    fields = ["name", "initial_capital", "known_coverage", "unmodeled_weight",
              "pnl_on_identified_exposures", "portfolio_pnl", "ending_value"]
    _write_csv(directory, "scenario_summary.csv", ["currency", *fields],
               ({"currency": currency, **scenario} for scenario in scenarios))
    _write_csv(directory, "scenario_issuer_pnl.csv",
               ["name", "currency", "issuer_id", "weight", "shock_source", "return_shock",
                "direct_pnl", "indirect_pnl", "pnl"], (
                   {"name": scenario["name"], "currency": currency, **impact}
                   for scenario in scenarios for impact in scenario["issuer_impacts"]
               ))


def _save(figure, directory, name):
    with (directory / name).open("xb") as output:
        figure.savefig(output, format="png", dpi=145)


def _empty(axis, message):
    axis.set_axis_off()
    axis.text(0.5, 0.5, message, ha="center", va="center", transform=axis.transAxes)


def _weight_axis(axis):
    axis.xaxis.set_major_formatter(PercentFormatter(xmax=1))
    axis.grid(axis="x", color="#dbe1e5", linewidth=0.65)
    axis.set_axisbelow(True)
    axis.spines[["top", "right"]].set_visible(False)


def _ordered_issuers(exposure):
    return sorted(exposure["issuers"], key=lambda row: (-row["total"], row["issuer_id"]))


def _unique_labels(names):
    counts = Counter(names.values())
    return {key: f"{name} ({key})" if counts[name] > 1 else name for key, name in names.items()}


def _direct_indirect(exposure, directory):
    issuers = _ordered_issuers(exposure)[:_ISSUER_LIMIT]
    figure = Figure(figsize=(8, max(2.7, 1.65 + 0.42 * len(issuers))), layout="constrained")
    axis = figure.subplots()
    figure.suptitle("Direct and fund-held issuer exposures")
    if not issuers:
        _empty(axis, "No identified issuer exposure")
    else:
        names = _unique_labels({row["issuer_id"]: row["issuer_name"] or row["issuer_id"] for row in issuers})
        positions = np.arange(len(issuers))
        direct = [row["direct"] for row in issuers]
        axis.barh(positions, direct, color=_BLUE, label="Direct")
        axis.barh(positions, [row["indirect"] for row in issuers], left=direct, color=_GREEN, label="Through funds")
        axis.set_yticks(positions, [names[row["issuer_id"]] for row in issuers])
        axis.invert_yaxis()
        axis.set_xlabel("Share of total portfolio")
        if len(exposure["issuers"]) > len(issuers):
            axis.set_title(f"Largest {len(issuers)} identified issuers", loc="left", fontsize=10)
        axis.legend(loc="best")
        _weight_axis(axis)
    _save(figure, directory, "issuer_direct_indirect.png")


def _issuer_concentration(exposure, directory):
    weights = [row["total"] for row in _ordered_issuers(exposure)]
    figure = Figure(figsize=(7, 4.4), layout="constrained")
    axis = figure.subplots()
    figure.suptitle("Cumulative issuer concentration")
    if not weights:
        _empty(axis, "No identified issuer exposure")
    else:
        cumulative = np.r_[0.0, np.cumsum(weights)]
        count = np.arange(len(cumulative))
        axis.plot(count, cumulative, color=_GREEN, linewidth=2.3)
        axis.fill_between(count, cumulative, color=_GREEN, alpha=0.09)
        axis.set(xlabel="Largest identified issuers included", ylabel="Share of total portfolio",
                 xlim=(0, len(weights)), ylim=(0, 1))
        axis.yaxis.set_major_formatter(PercentFormatter(xmax=1))
        axis.xaxis.set_major_locator(MaxNLocator(integer=True))
        axis.grid(axis="y", color="#dbe1e5", linewidth=0.65)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
        for rank in (1, 5, 10):
            if rank <= len(weights):
                axis.scatter(rank, cumulative[rank], color=_GREEN, s=24, zorder=3)
        axis.set_title(f"Identified equity covers {exposure['coverage']['identified_equity']:.1%} of the portfolio",
                       loc="left", fontsize=10)
    _save(figure, directory, "issuer_concentration.png")


def _overlap(exposure, directory):
    matrix = exposure["overlap_matrix"]
    ids = list(matrix)
    size = min(13, max(5.1, 3 + len(ids) * 0.6))
    figure = Figure(figsize=(size, size), layout="constrained")
    axis = figure.subplots()
    figure.suptitle("Weighted issuer overlap between funds")
    if not ids:
        _empty(axis, "No portfolio ETFs to compare")
        _save(figure, directory, "etf_overlap.png")
        return
    statuses = exposure["overlap_status_matrix"]
    values = np.array([[matrix[left].get(right) for right in ids] for left in ids], dtype=float)
    tickers = {row["fund_id"]: row["ticker"] for row in exposure["fund_coverage"]}
    names = _unique_labels({fund: tickers.get(fund) or fund for fund in ids})
    labels = [names[fund] for fund in ids]
    view = axis.imshow(values, cmap="Blues", vmin=0, vmax=1)
    axis.set_facecolor(_GRAY)
    axis.set_xticks(range(len(ids)), labels, rotation=35, ha="right")
    axis.set_yticks(range(len(ids)), labels)
    if len(ids) <= 12:
        for row, col in np.ndindex(values.shape):
            value = values[row, col]
            exact = statuses[ids[row]].get(ids[col]) == "exact"
            prefix = "" if exact else "≥"
            label = f"{prefix}{value:.1%}" if np.isfinite(value) else "—"
            axis.text(col, row, label, ha="center", va="center",
                      color="white" if value > 0.62 else "#243748")
        axis.set_title("≥ observed lower bound,  — unavailable", fontsize=10)
    else:
        bounds = [(row, col) for row, col in np.ndindex(values.shape) if np.isfinite(values[row, col])
                  and statuses[ids[row]].get(ids[col]) != "exact"]
        if bounds:
            rows, cols = zip(*bounds)
            axis.scatter(cols, rows, s=10, facecolors="none", edgecolors=_ORANGE, linewidths=0.7)
        axis.set_title("Circles mark observed lower bounds. Gray cells are unavailable.", fontsize=10)
    figure.colorbar(view, ax=axis, label="Share of shared issuer holdings",
                    format=PercentFormatter(xmax=1), shrink=0.82)
    _save(figure, directory, "etf_overlap.png")


def _sectors(exposure, directory):
    sectors = sorted(exposure["sectors"].items(), key=lambda row: (-row[1], row[0]))
    figure = Figure(figsize=(7.7, max(2.7, 1.6 + 0.4 * len(sectors))), layout="constrained")
    axis = figure.subplots()
    figure.suptitle("Identified equity allocation by sector")
    if not sectors:
        _empty(axis, "No identified equity sectors")
    else:
        positions = np.arange(len(sectors))
        values = [weight for _, weight in sectors]
        bars = axis.barh(positions, values, color=[_GRAY if name == "Unknown" else _BLUE for name, _ in sectors])
        axis.bar_label(bars, labels=[f"{value:.1%}" for value in values], padding=3)
        axis.set_yticks(positions, [name for name, _ in sectors])
        axis.invert_yaxis()
        axis.set(xlabel="Share of total portfolio", xlim=(0, max(max(values) * 1.15, 0.01)))
        _weight_axis(axis)
    _save(figure, directory, "sector_allocation.png")


def _table(axis, rows, columns, widths):
    axis.set_axis_off()
    table = axis.table(cellText=rows, colLabels=columns, cellLoc="left", colLoc="left",
                       colWidths=widths, loc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    table.scale(1, 1.4)
    for (row, _), cell in table.get_celld().items():
        cell.set_edgecolor("white")
        cell.set_facecolor(_GRAY if row == 0 else "#edf1f3")
        if row == 0:
            cell.set_text_props(weight="bold")


def _concentration_comparison(exposure, directory):
    ticker = exposure["ticker_concentration"]
    issuer = exposure["issuer_concentration"]
    full = issuer["status"] == "exact"
    issuer_label = "Issuer" if full else "Known issuer lower bound"
    figure = Figure(figsize=(10, 4.2), layout="constrained")
    axis, table = figure.subplots(1, 2, width_ratios=(1.4, 1))
    figure.suptitle("Ticker and issuer concentration")
    positions = np.arange(3)
    fields = ("largest", "top_five", "top_ten")
    axis.barh(positions - 0.18, [ticker[field] for field in fields], height=0.32,
              color=_BLUE, label="Ticker")
    axis.barh(positions + 0.18, [issuer[field] for field in fields], height=0.32,
              color=_GREEN, label=issuer_label)
    axis.set_yticks(positions, ["Largest", "Top five", "Top ten"])
    axis.invert_yaxis()
    axis.set(xlabel="Share of total portfolio", xlim=(0, 1.03))
    axis.legend(loc="best", fontsize="small")
    _weight_axis(axis)
    effective = issuer["effective_holdings"]
    hhi = f"{issuer['hhi']:.4f}" if full else f"≥{issuer['hhi']:.4f}"
    _table(table, [
        ("HHI", f"{ticker['hhi']:.4f}", hhi),
        ("Effective holdings", f"{ticker['effective_holdings']:.2f}",
         f"{effective:.2f}" if effective is not None else "Unavailable"),
    ], ("Measure", "Ticker", "Issuer"), (0.48, 0.22, 0.30))
    _save(figure, directory, "concentration_comparison.png")


def _coverage(exposure, directory):
    coverage = exposure["coverage"]
    unresolved = {}
    for row in exposure["unresolved"]:
        reason = row["reason"].replace("_", " ").capitalize()
        unresolved[reason] = unresolved.get(reason, 0) + row["weight"]
    reasons = sorted(unresolved.items(), key=lambda row: (-row[1], row[0]))
    figure = Figure(figsize=(9, max(3.1, 1.35 + 0.44 * len(reasons))), layout="constrained")
    overview, details = figure.subplots(1, 2, width_ratios=(0.9, 1.1))
    figure.suptitle(f"Holdings coverage through {exposure['as_of']}")
    _table(overview, [
        ("Identified equity", f"{coverage['identified_equity']:.2%}"),
        ("Non-equity", f"{coverage['non_equity']:.2%}"),
        ("Unresolved", f"{coverage['unresolved']:.2%}"),
        ("Total", f"{coverage['total']:.2%}"),
    ], ("Portfolio coverage", "Weight"), (0.68, 0.32))
    if reasons:
        _table(details, [(reason, f"{weight:.2%}") for reason, weight in reasons],
               ("Unresolved reason", "Weight"), (0.76, 0.24))
    else:
        _empty(details, "No unresolved weight")
    _save(figure, directory, "holdings_coverage.png")


def write_etf_artifacts(report, directory):
    """Write flat CSV extracts and exposure figures alongside the JSON report."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    results = report["results"]
    exposure = results["exposure"]
    _write_exposure_tables(exposure, directory)
    _write_overlap_tables(exposure, directory)
    _write_scenario_tables(results["scenarios"], report["experiment"].get("currency"), directory)
    _direct_indirect(exposure, directory)
    _issuer_concentration(exposure, directory)
    _overlap(exposure, directory)
    _sectors(exposure, directory)
    _concentration_comparison(exposure, directory)
    _coverage(exposure, directory)
