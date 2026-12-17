"""Streamlit composition root. The API owns all financial calculations."""

from copy import deepcopy
from dataclasses import dataclass

import streamlit as st

from src.api.ingestion import digest
from src.dashboard.advanced_pages import render_etf, render_factors, render_reverse
from src.dashboard.client import ApiClient, ApiError
from src.dashboard.data_io import csv_bytes, report_json, validate_request
from src.dashboard.downloads import download_report
from src.dashboard.editor import render_editor
from src.dashboard.market_pages import render_attribution, render_backtest, render_historical, render_portfolio
from src.dashboard.reliability_page import REJECTED_FREEZE, render_holdout, render_reliability
from src.dashboard.style import CSS


@dataclass(frozen=True)
class Page:
    slug: str
    endpoint: str
    demo: str
    title: str
    description: str
    renderer: object


PAGES = {
    page.title: page for page in (
        Page("portfolio", "/portfolio", "portfolio-lab", "Portfolio overview",
             "Review cumulative performance, portfolio risk and target allocations.", render_portfolio),
        Page("backtest", "/strategy/backtest", "strategy-v1", "Backtesting",
             "Compare next-open strategy execution with buy-and-hold.", render_backtest),
        Page("reliability", "/strategy/walk-forward/development", "reliability-v1", "Strategy reliability",
             "Compare walk-forward folds and score a separately frozen holdout.", render_reliability),
        Page("attribution", "/risk/attribution", "attribution", "Risk attribution",
             "Separate portfolio weights from contributions to volatility.", render_attribution),
        Page("historical", "/stress/historical", "historical-stress", "Historical stress",
             "Replay declared exposures against dated market scenarios.", render_historical),
        Page("factors", "/stress/factors", "factor-shocks", "Factor modeling",
             "Inspect sensitivities and apply single-period forward shocks.", render_factors),
        Page("reverse", "/stress/reverse", "reverse-stress", "Reverse stress",
             "Find the smallest modeled shock that reaches a loss target under the selected constraints.", render_reverse),
        Page("etf", "/etf/shocks", "etf-shocks", "ETF exposure",
             "Trace direct and fund-held issuer exposure, overlap and unresolved weights.", render_etf),
    )
}
METHODOLOGY = "Data & methodology"
ETF_ONLY = Page("etf-exposure", "/etf/exposure", "etf-exposure", "ETF exposure",
                PAGES["ETF exposure"].description, render_etf)


def _state():
    return st.session_state.setdefault(
        "laboratory", {"drafts": {}, "runs": {}, "generation": {}, "demo_errors": {},
                       "overview_attempted": False, "health": None, "version": None},
    )


def _health(client, state):
    try:
        state["health"] = client.health()
    except ApiError:
        state["health"] = {}


def _backend_error(error, state):
    if error.code == "backend_unavailable":
        state["health"] = {}
        state["version"] = None


def _sidebar(client, state):
    with st.sidebar:
        st.html("""
        <div class="lab-brand">
          <div class="lab-logo" aria-hidden="true">↗</div>
          <div><div class="lab-brand-name">Portfolio Risk<br>&amp; Resilience Lab</div>
          <div class="lab-sub">Research workspace</div></div>
        </div>
        """)
        section = st.radio("Research sections", [*PAGES, METHODOLOGY], key="lab_navigation",
                           label_visibility="collapsed")
        st.divider()
        if state["health"] is None and client:
            _health(client, state)
        st.caption("● Backend connected" if state["health"] else "○ Backend unavailable")
        if st.button("Check backend", key="check-backend") and client:
            _health(client, state)
            state["demo_errors"].clear()
            state["version"] = None
            st.rerun()
    return section


def _title(title, description):
    # Callers pass fixed interface copy only.
    st.html(f'<h1 class="lab-title">{title}</h1>'
            f'<p class="lab-description">{description}</p>')


def _template(client, state, page, *, force):
    if page.slug not in state["drafts"] and (force or page.slug not in state["demo_errors"]):
        try:
            state["drafts"][page.slug] = client.dataset(page.demo)["request"]
            state["demo_errors"].pop(page.slug, None)
        except (ApiError, KeyError) as error:
            if isinstance(error, ApiError):
                _backend_error(error, state)
            state["demo_errors"][page.slug] = (
                str(error) if isinstance(error, ApiError) else "The backend demonstration is incomplete."
            )
    if page.slug in state["demo_errors"]:
        st.error(state["demo_errors"][page.slug])
    return state["drafts"].get(page.slug)


def _store_run(client, state, page, payload, *, synthetic):
    current = state["runs"].get(page.slug)
    try:
        revision = digest(validate_request(page.endpoint, payload))
    except ValueError:
        st.error("The analysis request is incompatible with this dashboard.")
        return
    rejected_freeze = page.slug == "reliability" and REJECTED_FREEZE in st.session_state
    if (current and not synthetic and not current["synthetic"] and current["revision"] == revision
            and not current.get("freeze_invalidated") and not rejected_freeze):
        st.info("The report already reflects these inputs.")
        return
    try:
        with st.spinner("Running analysis…"):
            report = client.demo(page.demo) if synthetic else client.analyze(page.endpoint, payload)
        state["runs"][page.slug] = {
            "report": report, "payload": deepcopy(payload), "revision": revision, "synthetic": synthetic,
        }
        if page.slug == "reliability":
            st.session_state.pop(REJECTED_FREEZE, None)
    except ApiError as error:
        _backend_error(error, state)
        st.error(str(error))
        if current:
            st.caption("Showing the last completed report.")


def _provenance_label(report):
    source = report["reproducibility"].get("data_provenance", {})
    if not isinstance(source, dict):
        return "Unverified data provenance"
    if source.get("classification") == "synthetic":
        return "Synthetic demo · bundled input"
    declared = source.get("declared")
    kind = declared.get("kind") if isinstance(declared, dict) else None
    if kind == "historical_market":
        return "Historical market data · user-provided, unverified"
    if kind == "synthetic":
        return "Synthetic data · user-provided, unverified"
    return "User-provided data · unverified provenance"


def _exports(report, tables, slug):
    with st.expander("Export and provenance"):
        first, second = st.columns(2)
        with first:
            download_report("Download report JSON", report_json(report), filename=f"{slug}.json",
                            mime="application/json", key=f"json:{slug}")
        available = [name for name, records in tables.items() if len(records)]
        if available:
            choice = second.selectbox("CSV table", available, format_func=lambda value: value.replace("_", " ").title(),
                                      key=f"table:{slug}")
            with second:
                download_report("Download table CSV", csv_bytes(tables[choice]), filename=f"{choice}.csv",
                                mime="text/csv", key=f"csv:{slug}:{choice}")
        st.caption("JSON includes results, assumptions and data hashes. CSV exports escape spreadsheet formulas.")
        st.json({name: report[name] for name in ("coverage", "assumptions", "reproducibility")}, expanded=False)


def _analysis(client, state, page):
    left, right = st.columns([4, 1.25], vertical_alignment="center")
    with left:
        _title(page.title, page.description)
    if not client:
        st.info("Start the local backend to run the demonstration or submit a request.")
        return
    manual_demo = right.button("Run synthetic demo", key=f"demo:{page.slug}", type="primary", width="stretch")
    auto_demo = page.slug == "portfolio" and not state["overview_attempted"]
    if auto_demo:
        state["overview_attempted"] = True
    template = _template(client, state, page, force=manual_demo or auto_demo)
    if template is None:
        st.info("The analysis template is unavailable. Check the backend, then run the demo.")
        return
    if manual_demo:
        state["generation"][page.slug] = state["generation"].get(page.slug, 0) + 1
    # Running a bundled fixture resets its editor, so the report and visible
    # inputs have the same identity. Editing later never submits a request.
    if manual_demo or auto_demo:
        _store_run(client, state, page, template, synthetic=True)
    editor = render_editor(page.endpoint, template, slug=page.slug,
                           generation=state["generation"].get(page.slug, 0))
    if editor.submitted:
        if editor.request is None:
            st.error(editor.error or "Complete the input checks before running.")
        else:
            _store_run(client, state, page, editor.request, synthetic=False)
    active = state["runs"].get(page.slug)
    if not active:
        st.info("Run the bundled demo to explore this analysis, or configure a local request.")
        return
    report = active["report"]
    fresh = editor.request is not None and active["revision"] == digest(editor.request)
    if page.slug == "reliability" and not fresh:
        active["freeze_invalidated"] = True
    st.caption(_provenance_label(report))
    if not fresh:
        st.warning("Inputs have changed. The results below belong to the last completed run.")
    try:
        tables = page.renderer(report)
        if page.slug == "reliability":
            tables.update(render_holdout(
                report, client, active["payload"], frozen_valid=fresh and not active.get("freeze_invalidated", False),
            ))
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        st.error("The backend report does not contain the fields needed for this view.")
        return
    if report["warnings"]:
        with st.expander("Model notes"):
            for warning in report["warnings"]:
                st.text(warning)
    _exports(report, tables, page.slug)


def _methodology(client, state):
    _title(METHODOLOGY, "Review data coverage, provenance and the conventions used in this session.")
    if client and state["version"] is None:
        try:
            state["version"] = client.version()
        except ApiError as error:
            _backend_error(error, state)
            state["version"] = {}
            st.error(str(error))
    if state["version"]:
        st.metric("Backend version", state["version"]["application_version"])
        with st.expander("Backend source and dependencies"):
            st.json(state["version"], expanded=False)
    if state["runs"]:
        display = {page.slug: page.title for page in PAGES.values()} | {"etf-exposure": "ETF exposure (look-through only)"}
        slug = st.selectbox("Completed report", list(state["runs"]), format_func=display.__getitem__)
        report = state["runs"][slug]["report"]
        st.caption(_provenance_label(report))
        tabs = st.tabs(["Coverage", "Assumptions", "Reproducibility", "Warnings"])
        for tab, key in zip(tabs, ("coverage", "assumptions", "reproducibility", "warnings"), strict=True):
            with tab:
                st.json(report[key], expanded=False)
    else:
        st.info("Completed analyses appear here with their observed dates, hashes and model assumptions.")
    with st.container(border=True):
        st.subheader("Research conventions")
        st.markdown(
            "- Portfolio returns and historical replay use split- and dividend-adjusted closing prices. "
            "Strategy execution uses explicitly unadjusted, corporate-action-free open and close prices.\n"
            "- Historical stress applies declared exposures retrospectively. A session calendar checks "
            "the submitted dates. It does not independently verify where the data came from.\n"
            "- Factor and reverse stress are conditional models. Covariance-adjusted shock distance is "
            "a magnitude with no implied probability or return period.\n"
            "- ETF overlap measures underlying equity issuers. Coverage can be partial and historical "
            "security mappings remain unverified. Market holdings require a dated official disclosure."
        )


def main():
    st.set_page_config(page_title="Portfolio Risk & Resilience Lab", layout="wide", initial_sidebar_state="auto")
    st.html(CSS)
    state = _state()
    try:
        client = ApiClient()
    except ApiError as error:
        client = None
        st.error(str(error))
    section = _sidebar(client, state)
    if section == METHODOLOGY:
        _methodology(client, state)
        return
    page = PAGES[section]
    if section == "ETF exposure":
        scope = st.radio("ETF analysis", ("Exposure and shocks", "Exposure only"), horizontal=True)
        if scope == "Exposure only":
            page = ETF_ONLY
    _analysis(client, state, page)


main()
