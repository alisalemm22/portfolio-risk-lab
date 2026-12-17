# Portfolio Risk & Resilience Lab

A financial research application for testing how a portfolio behaves in ordinary markets, during historical drawdowns, and under specified shocks. It helps answer three questions. Does a trading rule hold up on unseen data? Which holdings drive risk? What combination of shocks would breach a loss limit?

![Portfolio overview showing a synthetic cumulative return chart, volatility, Sharpe ratio, drawdown, and allocation](docs/screenshots/portfolio.png)

[Dashboard screenshot gallery](docs/dashboard.md#verified-screenshots) · [Research results](docs/research-showcase.md) · [Technical handover](docs/learning/README.md) · [Three-minute demo](docs/career-materials.md#three-minute-demonstration)

## What you can investigate

| Question | Dashboard research |
| --- | --- |
| How did my allocation perform? | Portfolio overview reports compounded returns, annualized volatility, Sharpe ratio, drawdown and allocation. |
| Does a moving-average rule hold up? | Backtesting uses close signals and next-open fills with costs. Strategy reliability compares chronological folds, tests fee sensitivity and scores a separate frozen holdout. |
| Where is portfolio risk concentrated? | Risk attribution shows signed volatility contributions, rolling correlations and allocation concentration. |
| What happens under stress? | Historical stress replays declared episodes. Factor modeling fits exposures and prices hypothetical shocks. Reverse stress finds constrained shocks that reach a loss target. |
| What do my ETFs own in common? | ETF exposure shows overlapping issuer weights, sector exposure and the portion of the portfolio that can be modeled. |
| Can I reproduce the result? | Data & methodology shows available observation dates, hashes, assumptions and versions. Reports export to JSON and spreadsheet-safe CSV. |

## Run the offline demo

Clone this repository and check out `release/phase-6-final-audit` to review the 1.0 candidate before integration. With Docker Engine and Compose v2, run from the repository root.

```sh
PORTFOLIO_REVISION="$(git rev-parse HEAD)" docker compose up --build --wait
docker compose ps
```

Open `http://127.0.0.1:8501`. The portfolio loads a synthetic example. Use **Run synthetic demo** on other pages. The first build needs package and image registry access. All demos run on bundled data. Stop with `docker compose down`.

To run the services directly, install the locked CPython 3.12 dependencies, then use a terminal for each service.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-lock.txt
```

```sh
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8765 --no-proxy-headers --no-access-log
```

```sh
python -m streamlit run src/dashboard/app.py --server.address 127.0.0.1
```

The native API serves OpenAPI at `http://127.0.0.1:8765/docs`. The Compose API is private. See the [request and response examples](docs/backend-api.md) and [local and controlled-access operations guide](docs/deployment.md).

## Architecture

```mermaid
flowchart LR
    User[Browser] --> UI[Streamlit and Plotly]
    UI -->|Fixed JSON routes| API[FastAPI and Pydantic]
    API -->|Bounded subprocesses| Engine[Financial engines]
    CLI[Research CLI and versioned fixtures] --> Engine
    Engine --> Math[NumPy, pandas and SciPy]
    Engine --> Report[Results, assumptions and hashes]
    Report --> UI
```

Pandas aligns observations and handles time series. NumPy supplies matrix calculations and regression inputs. SciPy solves the constrained reverse-stress problem. FastAPI and Pydantic validate requests, and isolated Python processes enforce calculation deadlines. Streamlit and Plotly present and export the API results. Docker Compose provides private networking and resource limits. Playwright and GitHub Actions check browser behavior and deployment parity.

## Selected verified results

- A 30/20/30/20 AAPL, MSFT, SPY and JPM allocation returned **30.64%** with **13.96%** annualized volatility and **−9.91%** maximum drawdown over the declared 2024 sessions using adjusted closes and daily rebalancing. AAPL contributed **36.93%** of estimated volatility at a **30%** allocation. [Dates, provenance and reproduction](docs/research-showcase.md#portfolio-performance-and-risk-attribution)
- Replaying the same exposures in the COVID-19 scenario produced **−33.30%** with buy-and-hold and **−33.32%** with daily rebalancing. The portfolio allocation was declared retrospectively. [Scenario boundaries and benchmarks](docs/research-showcase.md#historical-market-stress)
- A short SPY walk-forward demonstration beat buy-and-hold in **0 of 3** development folds. In the frozen period both returned **1.07%** after modeled costs. [Date split and execution assumptions](docs/research-showcase.md#strategy-reliability)
- The synthetic ETF demo leaves **7% unresolved** and reports an **−11,100 USD** shock on identified exposures. Whole-portfolio P&L remains unavailable. [Fixture and official-data import](docs/research-showcase.md#etf-look-through-and-issuer-stress)

## Test and reproduce

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
  PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg python -m unittest discover -q
bash scripts/reproduce_offline.sh /tmp/portfolio-offline-reports
python scripts/check_financial_examples.py /tmp/portfolio-offline-reports
```

Use a new report directory for each run. The CLI runs nine versioned synthetic reports, including separate development and holdout steps. CI also builds both containers, checks health and financial parity, exercises all nine dashboard sections, verifies holdout scoring across a backend restart and archives the image and dependency reports. [Phase 6 review and current checks](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks)

## Financial scope

Adjusted-close research uses a total-return proxy in one declared currency. Trade simulation uses consistent unadjusted open and close observations without corporate actions. The moving-average simulator models long-only fractional exposure or cash, fees and slippage. Risk estimates use daily observations, 252-session annualization and a zero Sharpe risk-free rate. Chronological folds reset capital independently. Factor and reverse-stress results are conditional scenarios. Holdings coverage and unresolved allocations remain visible. The application is designed for research and controlled demonstrations.

## Documentation

| Guide | Contents |
| --- | --- |
| [Research reference](docs/research-reference.md) · [Financial audit](docs/financial-audit.md) | Engine conventions, formulas, hand checks and edge cases |
| [Research showcase](docs/research-showcase.md) | Fresh market runs, synthetic results, dates, commands and data limitations |
| [API](docs/backend-api.md) · [Dashboard](docs/dashboard.md) · [Deployment](docs/deployment.md) | Contracts, uploads, screenshots, configuration and troubleshooting |
| [Security audit](docs/security-audit.md) · [Integration preflight](docs/integration-preflight.md) · [1.0 release readiness](docs/release-1.0.md) | Scan results, residual risks, stacked review and release procedure |
| [Learning directory](docs/learning/README.md) · [Career materials](docs/career-materials.md) | Code walkthroughs from PR #1, exercises, interview practice and résumé examples |
