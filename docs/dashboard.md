# Portfolio Risk & Resilience Lab dashboard

## Run locally

For the containerized workflow, persistent signing keys, and health
checks, see the [deployment guide](deployment.md). The commands below
run the development services directly from a checkout.

Use CPython 3.12 and install the locked dependencies from the repository root.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-lock.txt
```

Run the API in one terminal and the dashboard in another with the same environment.

```sh
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8765 \
  --no-proxy-headers --no-access-log
```

```sh
python -m streamlit run src/dashboard/app.py --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501`. The local API address defaults to
`http://127.0.0.1:8765`. An operator can set `PORTFOLIO_DASHBOARD_API_URL`
to another trusted HTTP(S) origin. The dashboard calls fixed API routes
server-side and uses neither arbitrary URLs nor filesystem paths from the UI.

## Offline demonstration

The initial Portfolio overview runs one small, synthetic portfolio. Each
other research page runs its bundled example after **Run synthetic demo**
is selected. No external data downloads or API keys are involved.
The portfolio example covers 66 scored sessions and reports a 6.61%
cumulative return, 4.80% annualized volatility, a 5.12 Sharpe ratio
and a −2.70% maximum drawdown in the dashboard’s display precision.

| Page | What to inspect |
|---|---|
| Portfolio overview | API-generated cumulative return path, annualized volatility, Sharpe, drawdown, and target allocation |
| Backtesting | Strategy and benchmark equity, next-open trade ledger, signals, and execution costs |
| Strategy reliability | Walk-forward fold outcomes, candidate stability, cost cases, and the frozen holdout |
| Risk attribution | Marginal and component volatility, signed risk contributions, correlations, and allocation versus risk concentration |
| Historical stress | Policies, benchmark, drawdowns, recovery, ending weights, and asset P&L |
| Factor modeling | Betas, diagnostics, factor covariance and correlation, shock P&L, and fit-window sensitivity |
| Reverse stress | Feasibility by target, constrained and analytical magnitude, optimized shocks, binding constraints, and model sensitivity |
| ETF exposure | Exposure-only or exposure-and-shocks mode, issuer overlap, coverage, and unresolved allocations |
| Data & methodology | Completed report provenance, coverage, assumptions, hashes, software versions, and warnings |

Use **Inputs and parameters** to edit a prepared case, then **Run with
current inputs** to submit it. Edits alone never submit an analysis.
**Export and provenance** downloads the full report JSON or a selected
CSV table. The JSON retains provenance and calculation metadata while
removing the freeze token. CSV protects text that a spreadsheet might
interpret as a formula and retains raw numeric units. Nulls are blank in
CSV and appear as an em dash or unavailable label in the interface. Use
the report export controls for CSV. Table previews retain interactive
sorting and exploration.

## Uploads and holdout

In **Inputs and parameters**, choose **Local uploads**. Download the
request and field templates from the page. Submit a complete API request
JSON or fill the request with per-field inputs and editable parameters.
Use the data preview to check dimensions and date labels before running.

| Input | CSV | JSON |
|---|---|---|
| Prices, asset returns or factor observations | `Date` and named numeric columns | `{"dates":[...],"columns":{"NAME":[...]}}` |
| Expected calendar | A single `Date` column | ISO date array or `{"dates":[...]}` |
| Dated ETF holdings | Phase 4 CSV contract with publication date, issuer IDs and provenance | Holding objects in an array or `{"holdings":[...]}` |
| Complete request | | The strict request object for the selected endpoint |

Dates are unique and ascending. A blank cell in a table stays null.
Returns and weights are decimal fractions. Fees and rate shocks use
basis points where the API specifies them. Backtesting and reliability
require an explicit unadjusted, corporate-action-free price basis and
`Open` and `Close` columns. Adjusted closes are for the portfolio,
attribution, and historical replay models. User-supplied sources and
historical issuer mappings remain unverified. Official ETF holdings
must be prepared locally from dated, permitted issuer or regulatory
disclosures using the [backend import workflow](backend-api.md).

Run the reliability development stage before exposing the holdout
observations to the app. A valid development result enables **Frozen
holdout**, with a synthetic holdout button or a separate local upload.
The session retains the exact submitted development request and signed
freeze. If development inputs change, the UI invalidates the freeze and
requires a new development run. A backend restart can invalidate the
token when a persistent signing key is absent. The protocol protects the
development calculation from holdout prices. It cannot establish whether
the researcher inspected the holdout elsewhere.

## Architecture and limitations

```mermaid
flowchart LR
    UI["Streamlit navigation and request editor"] --> Session["Per-session requests, reports and freeze"]
    UI --> Validation["Bounded CSV / JSON parsing and API schema validation"]
    Validation --> Client["Trusted-origin HTTP client"]
    Client --> API["FastAPI /api/v1"]
    API --> Engines["Financial engines"]
    Engines --> API --> Session --> Results["Plotly figures, tables and exports"]
```

`src/dashboard/app.py` coordinates the pages. The editor and data I/O
helpers validate and preview data. `market_pages.py`, `advanced_pages.py`,
and `reliability_page.py` render authoritative API fields. Chart sorting,
grouping, and unit formatting are presentation operations. The API now
exposes the already-calculated cumulative portfolio path and one
additional synthetic dataset for the dashboard.

Uploads are capped at 1 MiB per file, with stricter row and column
constraints per format. The assembled request also has a 1 MiB limit.
The HTTP client has a 20-second analysis read limit and checks a
25-second response budget while streaming. The API independently enforces
its process execution deadline. The client refuses redirects and caps
responses at 12 MiB. Uploaded observations and reports stay in each
browser session's Streamlit state. Report downloads travel over that
session's WebSocket to a short-lived browser file.
Unexpected API failures render controlled messages. Displaying values in
the UI can round them, while exports retain the raw values.

Reverse stress keeps infeasible targets and numerical solver failures
separate, and covariance-adjusted distance conveys neither probability
nor frequency. ETF overlap is underlying equity issuer overlap. Partial
disclosures leave a lower bound and may make full-portfolio P&L
unavailable. Historical scenario exposures are retrospective.

The dashboard uses loopback in the default Compose setup. The private
API enforces its own process limits and calculation deadlines. The
dashboard reports availability and overload safely and waits for an
explicit user action before submitting another analysis. See the
[deployment guide](deployment.md) for the controlled-access setup.

## Test and capture screenshots

```sh
MPLBACKEND=Agg python -m unittest discover -v
```

The automated suite uses Streamlit AppTest with an in-process FastAPI
backend and checks page flows, validation, isolated sessions, stale
holdouts, status rendering, and safe exports. The Chromium smoke script
runs against the two local servers and captures a desktop screenshot of
every implemented page, a scored holdout, and a mobile overview.

```sh
python -m pip install playwright==1.66.0
python scripts/dashboard_smoke.py --chromium /usr/bin/chromium \
  --screenshots /tmp/portfolio-dashboard-screenshots
```

The browser driver is only needed for the optional smoke script and
screenshots. Run it in a separate virtual environment if you want to
leave the application dependency lock intact. See the
[stacked integration preflight](integration-preflight.md) for review order.

## Verified screenshots

Captured in Chromium against the Phase 6 release-candidate API using bundled synthetic data.

| Research page | Capture |
|---|---|
| Portfolio overview | [Desktop](screenshots/portfolio.png) · [Mobile](screenshots/portfolio-mobile.png) |
| Backtesting | [Strategy and benchmark](screenshots/backtesting.png) |
| Strategy reliability | [Development folds](screenshots/reliability.png) · [Scored frozen holdout](screenshots/holdout.png) |
| Risk attribution | [Risk contributions and correlations](screenshots/attribution.png) |
| Historical stress | [Scenario equity and drawdown](screenshots/historical-stress.png) |
| Factor modeling | [Model estimates and factor correlations](screenshots/factors.png) |
| Reverse stress | [Vulnerability frontier](screenshots/reverse-stress.png) |
| ETF exposure | [Direct and indirect exposures](screenshots/etf.png) |
| Data & methodology | [Coverage and research conventions](screenshots/methodology.png) |
