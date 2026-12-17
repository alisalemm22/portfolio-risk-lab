# Portfolio and interview materials

Use the wording that matches what you can personally explain and demonstrate. This project used AI coding agents for implementation, testing and documentation. The project owner set the research goals, phased scope, financial constraints and acceptance criteria. “Defined and directed” describes that role. Add first-person implementation or validation claims after you perform and can explain that work. The 1.0 candidate is open for review. [Project README](../README.md) · [Release review](https://github.com/alisalemm22/portfolio-risk-lab/pull/13)

## Résumé options

| Application | Evidence-based project description or bullet |
| --- | --- |
| Software engineering | Defined and directed development of a Python financial research application with FastAPI, Streamlit, and Docker Compose. The release candidate verifies 232 offline tests, browser workflows and container-to-engine parity in GitHub Actions. |
| Software engineering, operations emphasis | Specified a private backend for CPU-bound research requests, with subprocess deadlines, bounded admission and persistent holdout signing. The candidate verifies process cleanup and token reuse after a same-key restart. |
| Data analytics | Designed reproducible experiments with explicit calendars, data hashes and parameter records. Compared SPY moving-average rules across chronological folds and a separated holdout, finding benchmark wins in zero of three development folds in the dated demo. |
| Data analytics, presentation emphasis | Created the requirements for an interactive Streamlit and Plotly research dashboard where users compare risk estimates and audit source coverage, declared data assumptions and report metadata. |
| Financial analytics and risk | Defined research cases for volatility attribution, historical replay and constrained reverse stress. In a dated four-asset study, AAPL accounted for 36.93% of estimated volatility at a 30% weight. |
| Financial analytics and risk, model emphasis | Designed an illustrative loss frontier under documented factor bounds. A 30% loss was reachable in one fit and infeasible in a longer sample, illustrating sensitivity to the estimated coefficients. |
| Fintech | Designed a self-contained portfolio research workflow from validated CSV/JSON inputs through versioned financial calculations and auditable reports. It separates trade execution prices from adjusted-close research and preserves partial ETF coverage. |
| Fintech, controls emphasis | Specified safeguards for next-open fill timing, out-of-sample strategy evaluation, bounded API requests and restricted local deployment. The synthetic report downloads and holdout path are covered by automated browser checks. |

[Verified examples and methods](research-showcase.md) · [Hosted evidence](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks)

## One-minute explanation

“I wanted to understand which holdings drive portfolio risk and whether an investment strategy still looks sound after including realistic costs and unseen data. I defined a series of research questions and acceptance criteria, then used AI coding agents to help implement and test the platform. I can show where research inputs meet the Python engines, how the app prevents close-based signals from trading at the same close, and how the dashboard keeps unverified data visible. One example uses 2024 returns for AAPL, MSFT, SPY and JPM. AAPL was 30% of the money and about 37% of estimated volatility. The estimate depends on the sample and correlations. The demo uses a pinned environment, and small fixtures make the key calculations reproducible.”

## Three-minute demonstration

1. **0:00–0:35.** Open Portfolio overview. Point out the bundled data label, cumulative curve, drawdown and allocation. Explain that a 5% fall followed by a 5% rise compounds to a 0.25% loss. Use the hand-check fixture when asked to show the arithmetic.
2. **0:35–1:20.** Run Backtesting. Trace one signal date to a later open in the ledger and point out the fee and slippage columns. In Strategy reliability, run development, inspect the fold comparisons and score the separate demo holdout. Explain why the development freeze happens first.
3. **1:20–2:15.** Run Risk attribution and compare allocation to signed volatility contributions. In Reverse stress, show a feasible result and an infeasible target. Explain that the frontier depends on the factor fit and input bounds.
4. **2:15–3:00.** Run ETF exposure and point out the unresolved allocation and unavailable whole-portfolio P&L. Open Data & methodology or download a report. End with the identical CLI inputs and the [CI evidence](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks).

## Technical architecture answer

“A Streamlit session owns the user input and completed reports. It prepares a typed request for FastAPI, which validates it and admits a bounded child process. Pandas aligns dates and ticker labels, NumPy handles the matrix computations and SciPy solves constrained shocks. The response carries results, assumptions, coverage and data hashes. The dashboard formats and renders those fields. I can run the same financial functions through a CLI on versioned synthetic data. CI compares those paths, tests timeout termination and uses Chromium to check reports, isolation and the restart workflow.” [API contracts](backend-api.md) · [Deployment diagram](deployment.md) · [Calculation walkthroughs](learning/README.md)
