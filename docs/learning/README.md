# Learn Portfolio Risk & Resilience Lab

Work through the chapters in pull-request order. Each pairs a small calculation with the function that runs it, one failure to reproduce, and a design tradeoff. Keep a notebook with your own trace, expected result and actual result. The [research reference](../research-reference.md) preserves original commands, and the [showcase](../research-showcase.md) gives observed market results and their coverage.

## Start here

1. Install the [locked CPython 3.12 environment](../../README.md#run-the-offline-demo). Learn to run a single test module with `python -m unittest tests.test_portfolio -v`.
2. Open `tests/fixtures/portfolio_v1.csv`. Read a row as a date and the associated observed prices, and a column as one ticker's time series. Learn Python dictionaries for weights, pandas Series for one labeled axis, DataFrames for row and column labels, lists of records for event ledgers, and NumPy arrays for numeric linear algebra.
3. Run the [nine offline reports and arithmetic checks](../../README.md#test-and-reproduce). Keep a copy of the assembled reports in a new temporary directory for each exercise.
4. Start the API and dashboard, then follow one value from a fixture into a Python result, the serialized response, a Plotly chart and a CSV download. Use the glossary for unfamiliar terms.

| Chapter | Phases | Study goal |
| --- | --- | --- |
| [1. Portfolio basics](01-foundation.md) | PRs #1–#2 | Understand label alignment, decimal returns, compounding, volatility, drawdown and reproducibility. |
| [2. Trade and strategy reliability](02-strategy.md) | PRs #3–#4 | Trace what the strategy observes, when it fills and how a training choice is evaluated on later data. |
| [3. Risk, stress and optimization](03-risk-and-stress.md) | PRs #5–#8 | Calculate covariance contributions, replay portfolio losses, fit factor slopes and defend the reverse optimization. |
| [4. ETF exposure and application](04-exposure-and-application.md) | PRs #9–#11 | Reconcile issuer exposures, follow API validation and signed holdout state, then trace browser rendering and report export. |
| [5. Deployment and audit](05-deployment-and-audit.md) | PRs #12–#13 | Explain resource controls, cancel a worker through tests, read scan reports and rehearse a merge stack. |

[Code-tracing exercises, modification exercises and interview answers](exercises-and-interviews.md) · [Glossary](glossary.md) · [Career materials and demo sequence](../career-materials.md)
