"""Walk-forward diagnostics and isolated frozen holdout controls."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import plotly.graph_objects as go
from pydantic import TypeAdapter, ValidationError
import streamlit as st

from src.api.schemas import DailyTable
from src.api.strategies import FreezeToken
from src.dashboard.client import ApiError
from src.dashboard.data_io import read_upload, report_json
from src.dashboard.downloads import download_report
from src.dashboard.visuals import PALETTE, basis_points, number, percent, plot, table


HOLDOUT_PATH = "/strategy/walk-forward/holdout"
HOLDOUT_FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "reliability_v1_holdout.csv"
HOLDOUT_SCORE = "reliability_holdout_score"
REJECTED_FREEZE = "reliability_rejected_freeze"
MAX_HOLDOUT_UPLOAD = 1024 * 1024
FREEZE_TOKEN_SCHEMA = TypeAdapter(FreezeToken)


def _metric_rows(folds):
    return [
        {
            "Fold": f"Fold {index}",
            "Training start": fold["training"]["start"],
            "Training end": fold["training"]["end"],
            "Evaluation start": fold["evaluation"]["start"],
            "Evaluation end": fold["evaluation"]["end"],
            "Evaluation sessions": fold["evaluation"]["sessions"],
            "Short window": fold["selected"]["parameters"]["short_window"],
            "Long window": fold["selected"]["parameters"]["long_window"],
            "Strategy net return": fold["strategy"]["net_return"],
            "Benchmark net return": fold["benchmark"]["net_return"],
            "Strategy drawdown": fold["strategy"]["max_drawdown"],
            "Evaluation minus training": fold["deterioration"]["evaluation_minus_training_net_return"],
        }
        for index, fold in enumerate(folds, 1)
    ]


def _candidates(result):
    sources = [(f"Fold {index}", fold) for index, fold in enumerate(result["folds"], 1)]
    sources.append(("Final refit", result["frozen"]))
    return [
        {
            "Training window": name,
            "Short window": candidate["parameters"]["short_window"],
            "Long window": candidate["parameters"]["long_window"],
            "Training net return": candidate["metrics"]["net_return"],
            "Training Sharpe": candidate["metrics"]["sharpe_ratio"],
            "Selected": candidate["parameters"] == source["selected"]["parameters"],
        }
        for name, source in sources
        for candidate in source["candidates"]
    ]


def _cost_rows(folds):
    return [
        {
            "Fold": label,
            "Fee (bps)": case["fee_bps"],
            "Slippage (bps)": case["slippage_bps"],
            "Strategy net return": case["strategy"]["net_return"],
            "Benchmark net return": case["benchmark"]["net_return"],
            "Strategy trading costs": case["strategy"]["total_trading_costs"],
        }
        for label, fold in folds
        for case in fold["cost_sensitivity"]
    ]


def _comparison_chart(rows):
    chart = go.Figure()
    dates = [[row["Evaluation start"], row["Evaluation end"]] for row in rows]
    for color, column, name in (
        (PALETTE[0], "Strategy net return", "Selected strategy"),
        (PALETTE[1], "Benchmark net return", "Buy-and-hold"),
    ):
        chart.add_bar(
            x=[row["Fold"] for row in rows],
            y=[row[column] for row in rows],
            customdata=dates,
            name=name,
            marker_color=color,
            hovertemplate=("%{x} · %{y:.2%}<br>%{customdata[0]} to %{customdata[1]}"
                           "<extra>%{fullData.name}</extra>"),
        )
    chart.update_layout(barmode="group", yaxis_title="Net return", yaxis_tickformat=".0%", xaxis_title="Evaluation fold")
    return chart


def _parameter_surface(rows, objective):
    windows = list(dict.fromkeys(row["Training window"] for row in rows))
    chosen = st.selectbox("Training window", options=windows, key="reliability_training_surface")
    field = "Training Sharpe" if objective == "sharpe_ratio" else "Training net return"
    values = {
        (row["Short window"], row["Long window"]): row[field]
        for row in rows if row["Training window"] == chosen
    }
    if not any(value is not None for value in values.values()):
        st.info("This training window has no defined scores for the selected objective.")
        return
    short_windows = sorted({short for short, _ in values})
    long_windows = sorted({long for _, long in values})
    mode = ".2f" if field == "Training Sharpe" else ".2%"
    heatmap = go.Figure(go.Heatmap(
        x=long_windows,
        y=short_windows,
        z=[[values.get((short, long)) for long in long_windows] for short in short_windows],
        colorscale=[[0, "#a03831"], [0.5, "#f0f5f6"], [1, "#087b70"]],
        zmid=0,
        colorbar={"title": field, "tickformat": mode},
        hovertemplate=f"Long %{{x}} sessions<br>Short %{{y}} sessions<br>{field} %{{z:{mode}}}<extra></extra>",
        hoverongaps=False,
    ))
    for item in rows:
        if item["Training window"] == chosen and item["Selected"] and item[field] is not None:
            heatmap.add_scatter(
                x=[item["Long window"]],
                y=[item["Short window"]],
                mode="markers",
                marker={"symbol": "diamond-open", "size": 20, "color": "#172839", "line": {"width": 2}},
                name="Selected windows",
                hovertemplate="Selected: short %{y}, long %{x}<extra></extra>",
            )
    heatmap.update_layout(xaxis_title="Long window (sessions)", yaxis_title="Short window (sessions)")
    heatmap.update_xaxes(type="category")
    heatmap.update_yaxes(type="category")
    plot(heatmap, key="reliability_parameter_surface", height=300)


def _cost_comparison(rows):
    folds = list(dict.fromkeys(row["Fold"] for row in rows))
    chosen = st.selectbox("Cost comparison fold", options=folds, key="reliability_cost_fold")
    selected = [row for row in rows if row["Fold"] == chosen]
    chart = go.Figure()
    for color, name, field in (
        (PALETTE[0], "Selected strategy", "Strategy net return"),
        (PALETTE[1], "Buy-and-hold", "Benchmark net return"),
    ):
        chart.add_bar(
            x=[f"{basis_points(row['Fee (bps)'])} fee · {basis_points(row['Slippage (bps)'])} slip"
               for row in selected],
            y=[row[field] for row in selected],
            name=name,
            marker_color=color,
            hovertemplate="%{x}<br>%{y:.2%}<extra>%{fullData.name}</extra>",
        )
    chart.update_layout(barmode="group", yaxis_title="Net return", yaxis_tickformat=".0%")
    plot(chart, key="reliability_cost_comparison", height=280)


def render_reliability(report):
    """Render evaluated folds and return native-value CSV tables."""
    result = report["results"]
    experiment = report.get("experiment", {})
    currency = experiment.get("currency", "USD")
    folds = result["folds"]
    diagnostics = result["diagnostics"]
    mode = "Expanding" if experiment.get("mode") == "expanding" else "Rolling"
    rows = _metric_rows(folds)
    candidates = _candidates(result)
    stability = [{
        "Short window": selected["short_window"],
        "Long window": selected["long_window"],
        "Selected folds": selected["count"],
    } for selected in diagnostics["parameter_selection_counts"]]
    costs = _cost_rows((f"Fold {index}", fold) for index, fold in enumerate(folds, 1))

    stats = st.columns(4)
    stats[0].metric("Evaluation folds", number(diagnostics["evaluation_folds"], 0))
    stats[1].metric("Beat benchmark", percent(diagnostics["benchmark_outperformance_rate"]))
    stats[2].metric("Window changes", number(diagnostics["parameter_switches_between_folds"], 0))
    stats[3].metric("Candidate trials", number(diagnostics["total_candidate_attempts"], 0))

    main, aside = st.columns([2.1, 1], gap="large")
    with main:
        st.subheader("Walk-forward returns")
        st.caption(f"{mode} training · each evaluation starts with the same capital")
        plot(_comparison_chart(rows), key="reliability_fold_returns", height=330)
    with aside:
        st.subheader("Parameter stability")
        st.caption("How often each moving-average pair was selected.")
        counts = go.Figure(go.Bar(
            x=[row["Selected folds"] for row in stability],
            y=[f'{row["Short window"]} / {row["Long window"]}' for row in stability],
            orientation="h",
            marker_color=PALETTE[0],
            hovertemplate="%{y} sessions · %{x} folds<extra></extra>",
        ))
        counts.update_layout(xaxis_title="Selected folds", yaxis_title="Short / long sessions")
        counts.update_xaxes(dtick=1)
        counts.update_yaxes(type="category")
        plot(counts, key="reliability_selection_counts", height=330)

    fold_tab, grid_tab, cost_tab = st.tabs(["Fold details", "Parameter surface", "Cost sensitivity"])
    with fold_tab:
        table(rows, key="reliability_fold_table", percent_columns=(
            "Strategy net return", "Benchmark net return", "Strategy drawdown", "Evaluation minus training",
        ))
    with grid_tab:
        _parameter_surface(candidates, experiment.get("objective", "net_return"))
    with cost_tab:
        if costs:
            _cost_comparison(costs)
            table(
                costs, key="reliability_cost_table", percent_columns=("Strategy net return", "Benchmark net return"),
                money_columns=("Strategy trading costs",), currency=currency,
            )
        else:
            st.info("Add fee and slippage scenarios in the analysis settings to compare trading costs.")
    return {
        "walk_forward_folds": rows,
        "training_candidates": candidates,
        "parameter_selection": stability,
        "walk_forward_costs": costs,
    }


def _holdout_table(raw, kind):
    validated = DailyTable.model_validate(read_upload(raw, kind))
    if set(validated.columns) != {"Open", "Close"}:
        raise ValueError("Holdout observations require exactly Open and Close columns.")
    return validated.model_dump(mode="json")


def _upload_preview(observations):
    return [
        {"Date": date, "Open": open_value, "Close": close_value}
        for date, open_value, close_value in zip(
            observations["dates"][:5], observations["columns"]["Open"][:5], observations["columns"]["Close"][:5],
            strict=True,
        )
    ]


def _holdout_result(report):
    result = report["results"]
    evaluation = result["evaluation"]
    currency = report.get("assumptions", {}).get("currency", "USD")
    stats = st.columns(3)
    stats[0].metric("Holdout strategy return", percent(result["strategy"]["net_return"]))
    stats[1].metric("Holdout benchmark return", percent(result["benchmark"]["net_return"]))
    stats[2].metric("Holdout sessions", number(evaluation["sessions"], 0))
    st.caption(f"Scored {evaluation['start']} through {evaluation['end']} with the frozen parameters.")
    metrics = [
        {
            "Account": label,
            "Net return": model["net_return"],
            "Maximum drawdown": model["max_drawdown"],
            "Sharpe ratio": model["sharpe_ratio"],
            "Trading costs": model["total_trading_costs"],
        }
        for label, model in (("Selected strategy", result["strategy"]), ("Buy-and-hold", result["benchmark"]))
    ]
    table(
        metrics, key="holdout_score_table", percent_columns=("Net return", "Maximum drawdown"),
        money_columns=("Trading costs",), currency=currency,
    )
    costs = _cost_rows([("Holdout", result)])
    if costs:
        with st.expander("Holdout cost sensitivity"):
            table(
                costs, key="holdout_cost_table", percent_columns=("Strategy net return", "Benchmark net return"),
                money_columns=("Strategy trading costs",), currency=currency,
            )
    download_report("Download holdout JSON", report_json(report), filename="holdout-report.json",
                    mime="application/json", key="holdout_json_download")
    return {"holdout_metrics": metrics, "holdout_costs": costs}


def render_holdout(report, client, development_payload, *, frozen_valid):
    """Unlock separate holdout scoring only for the exact frozen development request."""
    st.subheader("Frozen holdout")
    if not frozen_valid or not report or not development_payload or not report["results"].get("freeze_token"):
        st.session_state.pop(HOLDOUT_SCORE, None)
        st.info("Run development on the current inputs to freeze a holdout.")
        return {}
    result = report["results"]
    try:
        token = FREEZE_TOKEN_SCHEMA.validate_python(result["freeze_token"], strict=True)
    except ValidationError:
        st.session_state.pop(HOLDOUT_SCORE, None)
        st.error("The backend returned an invalid holdout freeze. Rerun development before scoring.")
        return {}
    freeze_id = sha256(token.encode("ascii")).hexdigest()
    if st.session_state.get(REJECTED_FREEZE) == freeze_id:
        st.info("Rerun development to obtain a fresh holdout freeze.")
        return {}
    frozen = result["frozen"]
    selected = frozen["selected"]["parameters"]
    st.caption(
        f"Frozen windows: {selected['short_window']} / {selected['long_window']} sessions. "
        f"Holdout: {frozen['holdout_start']} through {frozen['holdout_end']} ({frozen['holdout_sessions']} sessions)."
    )
    st.caption("Holdout observations enter scoring only after selection. Keep them separate during development.")

    provenance = report.get("reproducibility", {}).get("data_provenance", {})
    bundled_demo = (
        provenance.get("classification") == "synthetic"
        and provenance.get("verification") == "bundled_fixture"
        and provenance.get("dataset_id") == "reliability-v1"
    )
    uploaded = st.file_uploader(
        "Holdout observations", type=["csv", "json"], key=f"holdout_upload_{freeze_id}", max_upload_size=1,
        help="CSV with Date,Open,Close, or JSON with dates and columns. Supply only the designated holdout.",
    )
    data, input_id = None, None
    if uploaded is not None:
        if uploaded.size > MAX_HOLDOUT_UPLOAD:
            st.error("The holdout upload exceeds 1 MiB.")
        else:
            raw = uploaded.getvalue()
            input_id = sha256(raw).hexdigest()
            try:
                data = _holdout_table(raw, "request_json" if uploaded.name.lower().endswith(".json") else "table")
                with st.expander("Holdout data preview"):
                    table(_upload_preview(data), key="holdout_data_preview")
            except (UnicodeError, ValueError):
                st.error("Use valid dated Open and Close observations in CSV or JSON format.")

    cached = st.session_state.get(HOLDOUT_SCORE)
    expected_input = input_id if uploaded is not None else ("bundled_demo" if bundled_demo else None)
    if cached and (cached["freeze_id"], cached["input_id"]) != (freeze_id, expected_input):
        st.session_state.pop(HOLDOUT_SCORE)
        cached = None

    use_demo = bundled_demo and uploaded is None
    button_label = "Score demo holdout" if use_demo else "Score holdout"
    if st.button(button_label, key=f"holdout_score_{freeze_id}", disabled=not use_demo and data is None,
                 type="primary") and not cached:
        try:
            if use_demo:
                data = _holdout_table(HOLDOUT_FIXTURE.read_bytes(), "table")
            with st.spinner("Validating freeze and scoring holdout…"):
                scored = client.analyze(HOLDOUT_PATH, {
                    "development": development_payload, "freeze_token": token, "holdout_prices": data,
                })
            cached = {"freeze_id": freeze_id, "input_id": expected_input, "report": scored}
            st.session_state[HOLDOUT_SCORE] = cached
        except ApiError as error:
            st.error(str(error))
            if error.code == "invalid_holdout_freeze":
                st.session_state[REJECTED_FREEZE] = freeze_id
            elif error.status_code == 422:
                st.caption("Check the holdout observations. If the freeze was rejected, rerun development.")
        except (OSError, UnicodeError, ValueError):
            st.error("The bundled holdout observations could not be loaded.")
    if cached:
        origin = "Bundled synthetic holdout" if cached["input_id"] == "bundled_demo" else "Uploaded holdout"
        st.caption(origin)
        return _holdout_result(cached["report"])
    return {}
