"""Bounded, session-local editors for research requests."""

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json

import pandas as pd
import streamlit as st

from src.dashboard.data_io import MAX_UPLOAD_BYTES, REQUEST_MODELS, read_upload, template_bytes, validate_request
from src.research_inputs import decode_json


DATA_INPUTS = {
    "prices": ("Price observations", "table"),
    "asset_returns": ("Asset returns in decimal units", "table"),
    "factor_observations": ("Factor observations in declared units", "table"),
    "session_calendar": ("Expected trading sessions", "calendar"),
    "holdings": ("Dated ETF holdings", "holdings"),
}
FIELD_LABELS = {
    "as_of": "As of (YYYY-MM-DD)",
    "start": "Start session (YYYY-MM-DD)",
    "end": "End session (YYYY-MM-DD)",
    "exposure_as_of": "Exposure snapshot date (YYYY-MM-DD)",
    "holdout_start": "Holdout starts (YYYY-MM-DD)",
    "holdout_end": "Holdout ends (YYYY-MM-DD)",
    "holdout_sessions": "Holdout sessions",
    "weights": "Portfolio weights (decimal fractions)",
    "short_window": "Short moving-average window (sessions)",
    "long_window": "Long moving-average window (sessions)",
    "fee_bps": "Trading fee (bp)",
    "slippage_bps": "Slippage per fill (bp)",
    "price_basis": "Execution price basis",
    "price_adjustment": "Price adjustment convention",
    "train_sessions": "Training sessions",
    "evaluation_sessions": "Evaluation sessions",
    "short_windows": "Candidate short windows (JSON)",
    "long_windows": "Candidate long windows (JSON)",
    "scope": "Analysis scope",
    "securities": "Security and issuer directory (JSON)",
    "factor_units": "Factor units (JSON)",
    "factor_bounds": "Factor bounds and directions (JSON)",
    "target_losses": "Loss targets and units (JSON)",
    "sensitivity_windows": "Sensitivity windows (JSON)",
    "bound_scenarios": "Alternative constraint scenarios (JSON)",
    "scenarios": "Scenarios (JSON)",
    "cost_scenarios": "Alternative cost settings in bp (JSON)",
}
OPTIONS = {
    "mode": ("rolling", "expanding"),
    "objective": ("net_return", "sharpe_ratio"),
    "covariance_assumption": ("correlated", "independent"),
    "price_adjustment": ("split_and_dividend_adjusted_close",),
    "price_basis": ("unadjusted_no_corporate_actions",),
}
PRIMARY_FIELDS = (
    "weights", "ticker", "start", "end", "as_of", "price_adjustment", "price_basis",
    "exposure_as_of", "short_window", "long_window", "starting_capital", "initial_capital",
    "fee_bps", "slippage_bps", "mode", "objective", "train_sessions", "evaluation_sessions",
    "holdout_sessions", "holdout_start", "holdout_end", "estimation_window", "rolling_window",
    "correlation_threshold", "covariance_assumption", "target_losses", "factor_bounds",
    "factor_units", "scenarios", "policies", "benchmark", "securities",
)


@dataclass
class Editor:
    request: dict | None
    error: str | None
    submitted: bool


def _cached_upload(widget, kind, token):
    if widget is None:
        return None
    if widget.size > MAX_UPLOAD_BYTES:
        raise ValueError("The selected file exceeds 1 MiB.")
    data = widget.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    phase = f"{kind}:{digest}"
    cache = st.session_state.setdefault("lab_uploads", {})
    entry = cache.get(token)
    if entry is None or entry[0] != phase:
        try:
            entry = (phase, read_upload(data, kind), None)
        except ValueError as error:
            entry = (phase, None, str(error))
        cache[token] = entry
    if entry[2]:
        raise ValueError(entry[2])
    return deepcopy(entry[1])


def _preview(value):
    if isinstance(value, dict) and "columns" in value:
        row_count = len(value["dates"])
        st.caption(f"{row_count:,} observations · first 6 displayed")
        st.dataframe(pd.DataFrame({"Date": value["dates"][:6]}
                                  | {k: v[:6] for k, v in value["columns"].items()}),
                     width="stretch", hide_index=True)
    elif isinstance(value, list) and value:
        st.caption(f"{len(value):,} rows · first 6 displayed")
        st.dataframe(value[:6] if isinstance(value[0], dict)
                     else [{"Date": date} for date in value[:6]], width="stretch", hide_index=True)


def _field(field, value, widget_key, *, require_basis):
    label = FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
    if field in OPTIONS:
        options = OPTIONS[field]
        if field == "price_basis" and require_basis:
            options = (None, *options)
            value = None
        selected = st.selectbox(label, options, index=options.index(value) if value in options else 0,
                                key=widget_key,
                                format_func=lambda v: (v.replace("_", " ") if v else "Declare a price basis"))
        return selected
    if isinstance(value, bool):
        return st.checkbox(label, value=value, key=widget_key)
    if isinstance(value, int):
        return st.number_input(label, value=value, step=1, key=widget_key)
    if isinstance(value, float):
        return st.number_input(label, value=value, step=0.1, key=widget_key)
    if isinstance(value, (dict, list)):
        text = st.text_area(label, value=json.dumps(value, indent=2), key=widget_key, height=145)
        try:
            return decode_json(text)
        except (ValueError, RecursionError) as error:
            raise ValueError(f"Check the JSON in {label}.") from error
    return st.text_input(label, value=value or "", key=widget_key).strip() or None


def render_editor(path, template, *, slug, generation):
    """Render editable values and an explicit submission action."""
    key = f"edit:{slug}:{generation}"
    error = None
    body = deepcopy(template)
    imported_revision = ""
    with st.expander("Inputs and parameters"):
        origin = st.radio("Input source", ("Bundled snapshot", "Local uploads"), horizontal=True, key=f"{key}:origin")
        local = origin == "Local uploads"
        parameters, datasets = st.tabs(["Parameters", "Data inputs"])
        with datasets:
            if local:
                st.caption("Submit inline data only. Each CSV or JSON file is limited to 1 MiB and the combined request is also bounded.")
                full = st.file_uploader("Complete request JSON", type=["json"], max_upload_size=1, key=f"{key}:request")
                st.download_button("Download request template", template_bytes("request_json", path),
                                   file_name="analysis-request.json", key=f"{key}:export-request")
                for field in DATA_INPUTS:
                    body.pop(field, None)
                try:
                    imported = _cached_upload(full, "request_json", f"{slug}:request")
                    if imported is not None:
                        body = validate_request(path, imported)
                        imported_revision = hashlib.sha256(full.getvalue()).hexdigest()[:16]
                except ValueError as failure:
                    error = str(failure)
                for field, (label, kind) in DATA_INPUTS.items():
                    if field not in REQUEST_MODELS[path].model_fields:
                        continue
                    upload = st.file_uploader(label, type=["csv", "json"], max_upload_size=1, key=f"{key}:{field}")
                    st.download_button(f"Download {label.lower()} CSV template", template_bytes(kind),
                                       file_name=f"{field}.csv", key=f"{key}:template:{field}")
                    if upload is not None:
                        form = f"{kind}_json" if upload.name.lower().endswith(".json") else kind
                        try:
                            body[field] = _cached_upload(upload, form, f"{slug}:{field}")
                        except ValueError as failure:
                            error = str(failure)
                    if body.get(field) is not None:
                        _preview(body[field])
            else:
                st.caption("Bundled demonstration data. These values are synthetic and do not describe market holdings.")
                for field, (label, _) in DATA_INPUTS.items():
                    if body.get(field) is not None:
                        st.markdown(f"**{label}**")
                        _preview(body[field])

        with parameters:
            scopes = ["historical_market", "synthetic", "user_provided", "unverified"]
            original = body.get("provenance")
            declared = original if isinstance(original, dict) else {}
            if local:
                chosen = declared.get("kind", "user_provided")
                selected = st.selectbox("Data provenance", scopes,
                                        index=scopes.index(chosen) if chosen in scopes else 2,
                                        key=f"{key}:kind", format_func=lambda value: value.replace("_", " "))
                label = st.text_input("Data source (optional)", value=declared.get("source") or "", max_chars=100,
                                      key=f"{key}:source")
                body["provenance"] = {"kind": selected, "source": label.strip() or None,
                                      "details": declared.get("details")}
            candidates = (set(template) | set(body)) & set(REQUEST_MODELS[path].model_fields)
            parameters_to_show = candidates - set(DATA_INPUTS) - {"provenance"}
            ordered = [field for field in PRIMARY_FIELDS if field in parameters_to_show]
            ordered.extend(sorted(parameters_to_show - set(ordered)))
            columns = st.columns(2)
            for index, field in enumerate(ordered):
                with columns[index % 2]:
                    try:
                        # Changing a JSON request or source resets the displayed draft values.
                        widget_key = f"{key}:value:{int(local)}:{imported_revision}:{field}"
                        body[field] = _field(field, body.get(field, template.get(field)), widget_key,
                                             require_basis=local and not imported_revision)
                    except (TypeError, ValueError) as failure:
                        error = str(failure) if isinstance(failure, ValueError) else "Check the parameter type."
            if error is None:
                try:
                    body = validate_request(path, body)
                except ValueError as failure:
                    error = str(failure)
            if error:
                st.caption(f"Input check · {error}")
            elif local:
                st.caption("Input schema is valid. The backend checks financial and session coverage after submission.")
            submitted = st.button("Run with current inputs", key=f"run:{slug}")
    return Editor(body if error is None else None, error, submitted)
