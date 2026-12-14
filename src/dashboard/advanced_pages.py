"""Present factor, reverse stress, and ETF reports from the API."""

import plotly.graph_objects as go
import streamlit as st

from .visuals import PALETTE, money, number, percent, plot, table


TEAL, BLUE, RUST = PALETTE[:3]
GRAY = "#64778a"
STATUS = {"success": "Solved", "infeasible": "Infeasible", "solver_failure": "Solver failure"}
UNITS = {"decimal_return": "Decimal return", "basis_points_change": "Basis point change"}


def _metrics(*entries):
    for column, (label, value) in zip(st.columns(len(entries)), entries, strict=True):
        column.metric(label, value)


def _currency(report):
    return report["experiment"].get("currency") or "USD"


def _matrix_rows(matrix, first_column="Factor"):
    return [{first_column: label, **{f"{first_column}: {key}": value for key, value in values.items()}}
            for label, values in matrix.items()]


def _correlation_plot(matrix, *, key):
    if not matrix:
        st.info("There are no correlations to display.")
        return
    labels = list(matrix)
    values = [[matrix[left].get(right) for right in labels] for left in labels]
    figure = go.Figure(go.Heatmap(
        x=labels, y=labels, z=values, zmin=-1, zmax=1, colorscale="RdBu",
        text=[[number(value) if value is not None else "—" for value in row] for row in values],
        texttemplate="%{text}", colorbar={"title": "Correlation"},
        hovertemplate="%{y} · %{x}: %{text}<extra></extra>",
    ))
    figure.update_yaxes(autorange="reversed")
    plot(figure, key=key)


def _signed_bars(rows, category, value, *, key, axis_label, currency=None, tickformat=None):
    valid = [row for row in rows if row.get(value) is not None]
    if not valid:
        st.info("No values are available for this chart.")
        return
    amounts = [row[value] for row in valid]
    hover = [money(amount, currency) if currency else number(amount) for amount in amounts]
    figure = go.Figure(go.Bar(
        y=[row[category] for row in valid], x=amounts, orientation="h",
        marker_color=[RUST if amount < 0 else TEAL for amount in amounts],
        customdata=hover, hovertemplate="%{y}: %{customdata}<extra></extra>",
    ))
    figure.update_yaxes(autorange="reversed")
    figure.update_xaxes(title_text=axis_label, tickformat=tickformat)
    plot(figure, key=key, height=max(220, min(550, 34 * len(valid) + 92)))


def _shock_rows(scenario, *, name):
    return [{
        "scenario": name, "factor": factor, "shock": shock["value"], "unit": UNITS.get(shock["unit"], shock["unit"]),
        "pnl": scenario.get("factor_pnl", {}).get(factor),
    } for factor, shock in scenario.get("shocks", {}).items()]


def _asset_pnl_rows(scenario, *, name):
    return [{
        "scenario": name, "asset": asset, "return_impact": scenario.get("asset_return_impacts", {}).get(asset),
        "pnl": pnl,
    } for asset, pnl in scenario.get("asset_pnl", {}).items()]


def _domain_notes(flags):
    if flags:
        messages = [
            f"{flag.get('factor', flag.get('ticker', 'Portfolio'))}: {flag['type'].replace('_', ' ')}"
            for flag in flags
        ]
        st.warning("Model domain warnings · " + " · ".join(messages))


def _pnl_contributions(factor_rows, asset_rows, *, currency, key):
    factor_panel, asset_panel = st.columns(2)
    with factor_panel:
        st.markdown("**Factor contributions**")
        _signed_bars(factor_rows, "factor", "pnl", key=f"{key}-factor", axis_label=f"P&L ({currency})",
                     currency=currency)
    with asset_panel:
        st.markdown("**Asset contributions**")
        _signed_bars(asset_rows, "asset", "pnl", key=f"{key}-asset", axis_label=f"P&L ({currency})",
                     currency=currency)


def _factor_tables(model):
    units = model["factor_units"]
    betas = [{"asset": ticker, **{f"Beta: {key}": value for key, value in fit["betas"].items()}}
             for ticker, fit in model["asset_models"].items()]
    exposure = [{"factor": factor, "unit": UNITS[units[factor]], "beta": beta}
                for factor, beta in model["portfolio_betas"].items()]
    regressions = [{
        "asset": ticker, "intercept": fit["intercept"], "r_squared": fit["r_squared"],
        "adjusted_r_squared": fit["adjusted_r_squared"], "residual_volatility": fit["residual_volatility"],
        "intercept_standard_error": fit["coefficient_standard_errors"]["intercept"],
    } for ticker, fit in model["asset_models"].items()]
    standard_errors = [{"asset": ticker, **{f"SE: {key}": value
                                            for key, value in fit["coefficient_standard_errors"]["betas"].items()}}
                       for ticker, fit in model["asset_models"].items()]
    diagnostics = [{
        "factor": factor, "unit": UNITS[units[factor]], "vif": vif,
        "observed_min": model["factor_observed_ranges"][factor]["min"],
        "observed_max": model["factor_observed_ranges"][factor]["max"],
    } for factor, vif in model["diagnostics"]["variance_inflation_factors"].items()]
    return betas, exposure, regressions, standard_errors, diagnostics


def _factor_sensitivity(model, sensitivity, scenarios):
    base_window = model["estimation"]["observations"]
    rows, case_rows = [], []
    for window, betas, cases in [
        (base_window, model["portfolio_betas"], scenarios),
        *((row["estimation_window"], row["portfolio_betas"], row["scenario_impacts"])
          for row in sensitivity["windows"]),
    ]:
        rows.extend({"window": window, "factor": factor, "beta": beta} for factor, beta in betas.items())
        case_rows.extend({
            "window": window, "scenario": case["name"], "return_impact": case["portfolio_return_impact"],
            "pnl": case["pnl"],
        } for case in cases)
    stability = [{"factor": factor, **values}
                 for factor, values in sensitivity["portfolio_beta_stability"].items()]
    return rows, case_rows, stability


def render_factors(report):
    """Show fitted exposures, model diagnostics, and incremental scenario impacts."""
    results = report["results"]
    model, scenarios = results["model"], results["scenarios"]
    currency = _currency(report)
    betas, exposure, regressions, standard_errors, diagnostics = _factor_tables(model)
    correlations = _matrix_rows(model["factor_correlation"])
    covariance = _matrix_rows(model["factor_covariance"])
    case_rows = [{
        "scenario": case["name"], "return_impact": case["portfolio_return_impact"],
        "pnl": case["pnl"], "ending_value": case["ending_value"], "domain_flags": len(case["domain_flags"]),
    } for case in scenarios]
    factor_pnl = [row for case in scenarios for row in _shock_rows(case, name=case["name"])]
    asset_pnl = [row for case in scenarios for row in _asset_pnl_rows(case, name=case["name"])]
    sensitivity, sensitivity_pnl, stability = _factor_sensitivity(model, results["sensitivity"], scenarios)

    fit_tab, shock_tab, sensitivity_tab = st.tabs(("Factor model", "Shock scenarios", "Window sensitivity"))
    with fit_tab:
        estimation = model["estimation"]
        _metrics(("Observations", str(estimation["observations"])),
                 ("Estimation end", estimation["end"]),
                 ("Condition number", number(model["diagnostics"]["condition_number"])))
        st.caption(f"Estimation starts {estimation['start']}. Residual degrees of freedom · "
                   f"{estimation['residual_degrees_of_freedom']}.")
        if model["diagnostics"]["high_multicollinearity"]:
            st.warning("High multicollinearity can make individual factor betas unstable.")
        st.markdown("**Portfolio factor exposures**")
        table(exposure, key="factor-port-betas")
        st.markdown("**Asset betas**")
        st.caption("Betas are measured in each factor’s native unit. Use the unit labels above when comparing exposures.")
        table(betas, key="factor-asset-betas")
        with st.expander("Regression diagnostics and covariance"):
            st.caption(f"Design rank · {model['diagnostics']['rank']} of {model['diagnostics']['design_columns']} columns.")
            table(regressions, key="factor-fits", percent_columns=("intercept", "residual_volatility",
                                                                   "r_squared", "adjusted_r_squared"))
            st.markdown("**Coefficient standard errors**")
            table(standard_errors, key="factor-coef-errors")
            st.markdown("**Variance inflation and observed factor ranges**")
            table(diagnostics, key="factor-vif")
            st.markdown("**Covariance in original factor units**")
            table(covariance, key="factor-cov")
        st.markdown("**Factor correlations**")
        _correlation_plot(model["factor_correlation"], key="factor-corr")

    with shock_tab:
        table(case_rows, key="factor-scenario-summary", percent_columns=("return_impact",),
              money_columns=("pnl", "ending_value"), currency=currency)
        if scenarios:
            choice = st.selectbox("Scenario", range(len(scenarios)),
                                  format_func=lambda index: scenarios[index]["name"], key="factor-scenario")
            case = scenarios[choice]
            _metrics(("Portfolio shock impact", percent(case["portfolio_return_impact"])),
                     ("Scenario P&L", money(case["pnl"], currency)),
                     ("Ending portfolio value", money(case["ending_value"], currency)))
            _domain_notes(case["domain_flags"])
            st.caption("Incremental shock P&L excludes the regression intercept and unexplained residual returns.")
            chosen_factors, chosen_assets = _shock_rows(case, name=case["name"]), _asset_pnl_rows(case, name=case["name"])
            _pnl_contributions(chosen_factors, chosen_assets, currency=currency, key="factor-pnl")
            table(chosen_factors, key="factor-scenario-factors", money_columns=("pnl",), currency=currency)
            table(chosen_assets, key="factor-scenario-assets", percent_columns=("return_impact",),
                  money_columns=("pnl",), currency=currency)

    with sensitivity_tab:
        if not results["sensitivity"]["windows"]:
            st.info("No alternative estimation windows were requested.")
        else:
            if any(row["unstable"] for row in stability):
                st.warning("One or more portfolio betas changed materially across the fitted windows.")
            st.caption("All windows use the same shock assumptions. Changes show sensitivity to the fitted sample.")
            table(sensitivity_pnl, key="factor-window-pnl", percent_columns=("return_impact",),
                  money_columns=("pnl",), currency=currency)
            table(stability, key="factor-beta-stability", percent_columns=("relative_range",))
            with st.expander("Portfolio betas by estimation window"):
                table(sensitivity, key="factor-window-betas")

    return {
        "asset_betas": betas, "portfolio_betas": exposure, "regression_diagnostics": regressions,
        "coefficient_standard_errors": standard_errors, "factor_diagnostics": diagnostics,
        "factor_covariance": covariance, "factor_correlations": correlations,
        "scenario_summary": case_rows, "factor_pnl": factor_pnl, "asset_pnl": asset_pnl,
        "window_betas": sensitivity, "window_pnl": sensitivity_pnl, "beta_stability": stability,
    }


def _reverse_rows(variants):
    summaries, shocks, factor_pnl, asset_pnl = [], [], [], []
    for variant in variants:
        for outcome in variant["outcomes"]:
            constrained, reference = outcome["solution"], outcome["unconstrained"]
            metadata = {
                "variant": variant["name"], "target_loss": outcome["target_loss_fraction"],
                "target_amount": outcome["target_loss_amount"],
            }
            summaries.append(metadata | {
                "status": outcome["status"], "reason": outcome["reason"],
                "achieved_loss": constrained["achieved_loss_fraction"] if constrained else None,
                "maximum_loss": outcome["maximum_loss_fraction"],
                "magnitude": constrained["magnitude"] if constrained else None,
                "reference_magnitude": reference["magnitude"] if reference else None,
                "binding_constraints": ", ".join(outcome["binding_constraints"]),
            })
            for label, solution in (("constrained", constrained), ("analytical_reference", reference)):
                if not solution:
                    continue
                solve_keys = metadata | {"solution": label}
                shocks.extend(solve_keys | {
                    "factor": factor, "shock": shock["value"], "unit": UNITS.get(shock["unit"], shock["unit"]),
                    "standardized_shock": solution["standardized_shocks"][factor],
                } for factor, shock in solution["factor_shocks"].items())
                forward = solution["forward"]
                factor_pnl.extend(solve_keys | {"factor": factor, "pnl": value}
                                  for factor, value in forward["factor_pnl"].items())
                asset_pnl.extend(solve_keys | {
                    "asset": ticker, "pnl": value, "return_impact": forward["asset_return_impacts"].get(ticker),
                } for ticker, value in forward["asset_pnl"].items())
    return summaries, shocks, factor_pnl, asset_pnl


def _frontier(variants):
    figure = go.Figure()
    primary = variants[0]
    for index, variant in enumerate(variants):
        outcomes = sorted(variant["outcomes"], key=lambda row: row["target_loss_fraction"])
        values = [row["solution"]["magnitude"] if row["solution"] else None for row in outcomes]
        if any(value is not None for value in values):
            figure.add_trace(go.Scatter(
                x=[row["target_loss_fraction"] for row in outcomes], y=values, mode="lines+markers",
                name=variant["name"], line={"color": PALETTE[index % len(PALETTE)]},
                hovertemplate="Target %{x:.1%}<br>Magnitude %{y:.3f}<extra>%{fullData.name}</extra>",
            ))
    reference = sorted(primary["outcomes"], key=lambda row: row["target_loss_fraction"])
    reference_values = [row["unconstrained"]["magnitude"] if row["unconstrained"] else None for row in reference]
    if any(value is not None for value in reference_values):
        figure.add_trace(go.Scatter(
            x=[row["target_loss_fraction"] for row in reference], y=reference_values,
            mode="lines+markers", name="Primary analytical reference", line={"color": GRAY, "dash": "dash"},
            hovertemplate="Target %{x:.1%}<br>Magnitude %{y:.3f}<extra>%{fullData.name}</extra>",
        ))
    if not figure.data:
        st.info("No shock magnitudes are available for the requested thresholds.")
        return
    figure.update_xaxes(title_text="Target portfolio loss", tickformat=".0%")
    figure.update_yaxes(title_text="Covariance-adjusted shock magnitude", rangemode="tozero")
    plot(figure, key="reverse-frontier", height=390)


def _binding_label(binding):
    parts = binding.split(":")
    if len(parts) == 3 and parts[0] == "factor":
        side = {"min": "lower", "max": "upper"}.get(parts[2], parts[2])
        return f"{parts[1]} {side} bound"
    if len(parts) == 3 and parts[0] == "asset":
        return f"{parts[1]} asset loss floor"
    return binding.replace("_", " ").capitalize()


def _reverse_details(outcome, *, currency):
    solved = outcome["solution"]
    reference = outcome["unconstrained"]
    _metrics(("Target loss", percent(outcome["target_loss_fraction"])),
             ("Achieved loss", percent(solved["achieved_loss_fraction"]) if solved else "Unavailable"),
             ("Maximum modeled loss", percent(outcome["maximum_loss_fraction"])))
    if outcome["status"] == "infeasible":
        st.warning("Infeasible under the selected bounds and asset-level constraints.")
    elif outcome["status"] == "solver_failure":
        st.error("Solver failure. No independently validated constrained solution is available.")
    if not solved and outcome["reason"]:
        st.caption(outcome["reason"].replace("_", " ").capitalize() + ".")

    if solved:
        _metrics(("Shock magnitude", number(solved["magnitude"])),
                 ("Analytical reference", number(reference["magnitude"]) if reference else "Unavailable"),
                 ("Ending portfolio value", money(solved["forward"]["ending_value"], currency)))
        binding = ", ".join(_binding_label(item) for item in outcome["binding_constraints"])
        st.caption(f"Binding constraints · {binding or 'None reported'}")
        st.markdown("**Optimized factor shocks**")
        shocks = [{
            "factor": factor, "shock": shock["value"], "unit": UNITS.get(shock["unit"], shock["unit"]),
            "standardized_shock": solved["standardized_shocks"][factor],
            "analytical_shock": reference["factor_shocks"][factor]["value"] if reference else None,
        } for factor, shock in solved["factor_shocks"].items()]
        _signed_bars(shocks, "factor", "standardized_shock", key="reverse-optimized-shocks",
                     axis_label="Standard deviations in the selected window")
        st.caption("The analytical reference does not enforce the financial bounds. Original shock units are shown below.")
        table(shocks, key="reverse-shocks-detail")
        forward = solved["forward"]
        _domain_notes(forward["domain_flags"])
        _pnl_contributions(_shock_rows(forward, name="Constrained"),
                           _asset_pnl_rows(forward, name="Constrained"), currency=currency, key="reverse-pnl")
    elif reference:
        with st.expander("Analytical reference without financial constraints"):
            _domain_notes(reference["forward"]["domain_flags"])
            rows = _shock_rows(reference["forward"], name="Analytical reference")
            table(rows, key="reverse-unconstrained-only", money_columns=("pnl",), currency=currency)
    with st.expander("Solver checks and effective bounds"):
        st.json({
            "solver": outcome["solver"], "violations": outcome["constraint_violations"],
            "effective_factor_bounds": outcome["effective_factor_bounds"],
            "tolerances": outcome["tolerances"],
        }, expanded=False)


def render_reverse(report):
    """Present feasible solutions, infeasible thresholds, and solver failures distinctly."""
    results = report["results"]
    variants, currency = results["variants"], _currency(report)
    summaries, shocks, factor_pnl, asset_pnl = _reverse_rows(variants)
    sensitivity = [{
        key: row[key] for key in ("variant", "target_loss_fraction", "primary_status", "variant_status",
                                  "largest_shock_change_in_primary_standard_deviations", "material_change")
    } for row in results["sensitivity"]]
    frontier_tab, solution_tab, sensitivity_tab = st.tabs(("Vulnerability frontier", "Optimized shocks", "Sensitivity"))
    with frontier_tab:
        _frontier(variants)
        st.caption("Shock magnitude is a covariance-adjusted distance. It does not estimate probability or frequency.")
        table([row | {"status": STATUS.get(row["status"], row["status"])} for row in summaries],
              key="reverse-targets", percent_columns=("target_loss", "achieved_loss", "maximum_loss"),
              money_columns=("target_amount",), currency=currency)
    with solution_tab:
        left, right = st.columns(2)
        variant_number = left.selectbox("Model setting", range(len(variants)),
                                        format_func=lambda index: variants[index]["name"], key="reverse-variant")
        outcomes = variants[variant_number]["outcomes"]
        outcome_number = right.selectbox(
            "Loss threshold", range(len(outcomes)),
            format_func=lambda index: f"{percent(outcomes[index]['target_loss_fraction'])} · "
                                      f"{STATUS.get(outcomes[index]['status'], outcomes[index]['status'])}",
            key="reverse-target",
        )
        _reverse_details(outcomes[outcome_number], currency=currency)
    with sensitivity_tab:
        st.caption("Each alternative changes one assumption. Shock changes are measured in primary-model standard deviations.")
        if any(row["material_change"] for row in sensitivity):
            st.warning("Some settings changed feasibility or materially changed the optimized shocks.")
        table(sensitivity, key="reverse-sensitivity", percent_columns=("target_loss_fraction",))
    return {"loss_targets": summaries, "factor_shocks": shocks, "factor_pnl": factor_pnl,
            "asset_pnl": asset_pnl, "model_sensitivity": sensitivity}


def _ticker_labels(rows):
    raw = [row.get("ticker") or row["fund_id"] for row in rows]
    return {row["fund_id"]: f"{label} ({row['fund_id']})" if raw.count(label) > 1 else label
            for row, label in zip(rows, raw, strict=True)}


def _issuer_chart(issuers):
    if not issuers:
        st.info("No underlying equity issuers were identified.")
        return
    selected = issuers[:12]
    labels = [row["issuer_name"] or row["issuer_id"] for row in selected]
    labels = [f"{label} ({row['issuer_id']})" if labels.count(label) > 1 else label
              for label, row in zip(labels, selected, strict=True)]
    figure = go.Figure()
    for column, name, color in (("direct", "Direct", BLUE), ("indirect", "Through funds", TEAL)):
        figure.add_trace(go.Bar(
            y=labels, x=[row[column] for row in selected], orientation="h", name=name,
            marker_color=color, hovertemplate="%{y}: %{x:.2%}<extra>%{fullData.name}</extra>",
        ))
    figure.update_layout(barmode="stack")
    figure.update_yaxes(autorange="reversed")
    figure.update_xaxes(tickformat=".0%", title_text="Share of original portfolio")
    plot(figure, key="etf-issuers", height=max(240, 30 * len(selected) + 102))
    if len(issuers) > len(selected):
        st.caption("Chart shows the largest 12 exposures. The table includes all identified issuers.")


def _etf_overlap(exposure):
    matrix, statuses = exposure["overlap_matrix"], exposure["overlap_status_matrix"]
    if not matrix:
        st.info("No portfolio funds to compare.")
        return
    labels = _ticker_labels(exposure["fund_coverage"])
    funds = list(matrix)
    names = [labels.get(fund, fund) for fund in funds]
    values = [[matrix[left][right] for right in funds] for left in funds]
    text = [[
        "Unavailable" if matrix[left][right] is None else (
            ("≥" if statuses[left][right] == "observed_lower_bound" else "") + percent(matrix[left][right])
        ) for right in funds
    ] for left in funds]
    heatmap = go.Heatmap(
        x=names, y=names, z=values, zmin=0, zmax=1, colorscale="Blues",
        customdata=text, hoverongaps=True,
        hovertemplate="%{x} · %{y}<br>%{customdata}<extra></extra>",
        colorbar={"title": "Weighted overlap", "tickformat": ".0%"},
    )
    figure = go.Figure(heatmap)
    if len(funds) <= 10:
        for row, x_name in enumerate(names):
            for column, y_name in enumerate(names):
                value = values[column][row]
                figure.add_annotation(
                    x=x_name, y=y_name, text="—" if value is None else text[column][row], showarrow=False,
                    font={"color": "#ffffff" if value is not None and value >= 0.65 else "#182c40"},
                )
    figure.update_yaxes(autorange="reversed")
    plot(figure, key="etf-overlap", height=max(300, min(640, 38 * len(funds) + 150)))
    st.caption("Weighted equity issuer overlap is the sum of minimum shared issuer weights. "
               "≥ marks an observed lower bound. A dash marks unavailable holdings.")


def _concentration_chart(exposure):
    labels = ("Largest", "Top five", "Top ten")
    columns = ("largest", "top_five", "top_ten")
    figure = go.Figure()
    for basis, name, color in (
        ("ticker_concentration", "Portfolio tickers", BLUE),
        ("issuer_concentration", "Identified issuers", TEAL),
    ):
        figure.add_trace(go.Bar(
            x=labels, y=[exposure[basis][column] for column in columns], name=name, marker_color=color,
            hovertemplate="%{x}: %{y:.2%}<extra>%{fullData.name}</extra>",
        ))
    figure.update_layout(barmode="group")
    figure.update_yaxes(tickformat=".0%", range=[0, 1.05], title_text="Share of original portfolio")
    plot(figure, key="etf-concentration", height=280)


def _exposure_tables(exposure):
    issuers, fund_contributions = [], []
    for row in exposure["issuers"]:
        issuers.append({key: value for key, value in row.items() if key != "fund_contributions"})
        fund_contributions.extend({
            "issuer_id": row["issuer_id"], "fund_id": fund, "allocation": value,
        } for fund, value in row["fund_contributions"].items())
    funds = [{key: value for key, value in row.items() if key != "snapshots"}
             for row in exposure["fund_coverage"]]
    snapshots = [{"portfolio_fund_id": row["fund_id"], **snapshot}
                 for row in exposure["fund_coverage"] for snapshot in row["snapshots"]]
    overlaps, shared = [], []
    for pair in exposure["fund_overlap"]:
        overlaps.append({key: value for key, value in pair.items() if key != "shared_issuers"})
        shared.extend({"left": pair["left"], "right": pair["right"], **row} for row in pair["shared_issuers"])
    return issuers, fund_contributions, funds, snapshots, overlaps, shared


def render_etf(report):
    """Show underlying exposures without redistributing unresolved allocations."""
    results, currency = report["results"], _currency(report)
    exposure = results["exposure"]
    scenarios = results.get("scenarios", [])
    issuers, fund_contributions, funds, snapshots, overlaps, shared = _exposure_tables(exposure)
    coverage = exposure["coverage"]
    concentration = [
        {"basis": "Portfolio tickers", **exposure["ticker_concentration"], "status": "exact"},
        {"basis": "Identified issuers", **exposure["issuer_concentration"]},
    ]
    unresolved = [row | {"path": " → ".join(row["path"])} for row in exposure["unresolved"]]
    sectors = [{"sector": key, "allocation": value} for key, value in exposure["sectors"].items()]
    industries = [{"industry": key, "allocation": value} for key, value in exposure["industries"].items()]
    shock_rows = [{
        "scenario": case["name"], "identified_pnl": case["pnl_on_identified_exposures"],
        "full_portfolio_pnl": case["portfolio_pnl"], "ending_value": case["ending_value"],
        "known_coverage": case["known_coverage"], "identified_equity_coverage": case.get("identified_equity_coverage"),
        "unmodeled_weight": case["unmodeled_weight"],
    } for case in scenarios]
    issuer_pnl = [{"scenario": case["name"], **row} for case in scenarios for row in case.get("issuer_impacts", [])]
    tabs = ("Issuer exposure", "Fund overlap", "Holdings coverage", "Issuer and sector shocks")
    issuer_tab, overlap_tab, coverage_tab, shock_tab = st.tabs(tabs)

    with issuer_tab:
        _metrics(("Largest ticker weight", percent(concentration[0]["largest"])),
                 ("Largest identified issuer", percent(concentration[1]["largest"])),
                 ("Identified equity", percent(coverage["identified_equity"])))
        st.markdown("**Direct and fund-held exposure**")
        _issuer_chart(issuers)
        table(issuers, key="etf-issuer-all", percent_columns=("direct", "indirect", "total"))
        st.markdown("**Ticker versus issuer concentration**")
        _concentration_chart(exposure)
        if concentration[1]["status"] == "lower_bound":
            st.warning("Observed issuer concentration is a lower bound because exposures remain unresolved.")
        table(concentration, key="etf-concentration-table", percent_columns=("largest", "top_five", "top_ten"))
        if concentration[1]["effective_holdings"] is None:
            st.caption("Effective issuer holdings are unavailable without full equity issuer coverage.")
        sector_panel, industry_panel = st.columns(2)
        with sector_panel:
            st.markdown("**Sector exposure**")
            figure = go.Figure(go.Bar(
                y=[row["sector"] for row in sectors], x=[row["allocation"] for row in sectors],
                marker_color=TEAL, orientation="h", hovertemplate="%{y}: %{x:.2%}<extra></extra>",
            ))
            if sectors:
                figure.update_xaxes(title_text="Share of original portfolio", tickformat=".0%")
                figure.update_yaxes(autorange="reversed")
                plot(figure, key="etf-sectors", height=max(235, min(500, 29 * len(sectors) + 105)))
            else:
                st.info("No identified sector exposure is available.")
        with industry_panel:
            st.markdown("**Industry exposure**")
            table(industries, key="etf-industry", percent_columns=("allocation",))
        with st.expander("Fund contributions by issuer"):
            table(fund_contributions, key="etf-issuer-contribs", percent_columns=("allocation",))

    with overlap_tab:
        _etf_overlap(exposure)
        table(overlaps, key="etf-fund-overlap", percent_columns=("overlap",))
        with st.expander("Shared underlying issuers"):
            table(shared, key="etf-overlap-issuers",
                  percent_columns=("left_weight", "right_weight", "shared_weight", "combined_portfolio_exposure",
                                   "total_portfolio_exposure"))
        with st.expander("Direct stock and fund overlap"):
            table(exposure["direct_fund_overlap"], key="etf-direct-fund-overlap",
                  percent_columns=("direct", "indirect", "total", "total_portfolio_exposure"))

    with coverage_tab:
        _metrics(("Identified equity", percent(coverage["identified_equity"])),
                 ("Known non-equity", percent(coverage["non_equity"])),
                 ("Unresolved allocation", percent(coverage["unresolved"])))
        st.caption(f"Exposure as of {exposure['as_of']}. Fund coverage rows describe the fund before portfolio weighting.")
        if not exposure["point_in_time"]:
            st.warning("Some selected disclosures have unknown publication dates.")
        st.caption("Historical issuer mappings are not independently verified by the API.")
        table(funds, key="etf-holdings-coverage",
              percent_columns=("portfolio_weight", "identified_equity", "non_equity", "unresolved", "total"))
        st.markdown("**Unresolved allocation by path**")
        table(unresolved, key="etf-unresolved", percent_columns=("weight",))
        st.markdown("**Holdings dates and sources**")
        table(snapshots, key="etf-snapshot-metadata")

    with shock_tab:
        if not scenarios:
            st.info("Run an issuer or sector shock to display hypothetical P&L.")
        else:
            table(shock_rows, key="etf-shock-summary",
                  percent_columns=("known_coverage", "identified_equity_coverage", "unmodeled_weight"),
                  money_columns=("identified_pnl", "full_portfolio_pnl", "ending_value"), currency=currency)
            selected = st.selectbox("Scenario", range(len(scenarios)),
                                    format_func=lambda index: scenarios[index]["name"], key="etf-shock-case")
            case = scenarios[selected]
            _metrics(
                ("P&L on identified exposures", money(case["pnl_on_identified_exposures"], currency)),
                ("Full portfolio P&L", money(case["portfolio_pnl"], currency)
                 if case["portfolio_pnl"] is not None else "Unavailable"),
                ("Unmodeled allocation", percent(case["unmodeled_weight"])),
            )
            if case["portfolio_pnl"] is None:
                st.warning("Full-portfolio P&L and ending value are unavailable while part of the portfolio is unmodeled.")
            st.caption("An issuer-specific shock overrides its sector shock. Known non-equity holdings stay unchanged.")
            detail = [row for row in issuer_pnl if row["scenario"] == case["name"]]
            _signed_bars(detail, "issuer_id", "pnl", key="etf-issuer-shock", axis_label=f"P&L ({currency})",
                         currency=currency)
            table(detail, key="etf-issuer-shock-detail", percent_columns=("weight", "return_shock"),
                  money_columns=("direct_pnl", "indirect_pnl", "pnl"), currency=currency)

    return {
        "issuer_exposure": issuers, "fund_contributions": fund_contributions, "sector_allocation": sectors,
        "industry_allocation": industries, "concentration": concentration, "fund_overlap": overlaps,
        "shared_issuers": shared, "overlap_matrix": _matrix_rows(exposure["overlap_matrix"], "Fund"),
        "overlap_status": _matrix_rows(exposure["overlap_status_matrix"], "Fund"),
        "direct_fund_overlap": exposure["direct_fund_overlap"],
        "portfolio_coverage": [{"category": key, "weight": value} for key, value in coverage.items()],
        "fund_coverage": funds, "snapshot_provenance": snapshots, "unresolved_allocation": unresolved,
        "non_equity": exposure["non_equity"], "shock_summary": shock_rows, "issuer_shock_pnl": issuer_pnl,
    }
