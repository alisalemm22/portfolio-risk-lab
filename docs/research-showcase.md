# Reproducible research showcase

The market figures below were recomputed from a fresh Yahoo Finance capture using yfinance 1.8.0 on 2026-12-16 UTC. The repository includes the experiment parameters and [capture manifest](../examples/market/showcase-snapshot.json) with SHA-256 digests. Keep downloaded snapshots private and check provider terms and data entitlements before acquiring or sharing data. A new retrieval can reflect corrections by the provider and give different hashes or slightly different results. Dates and source mappings describe submitted data, which provides limited evidence of independently verified market coverage.

## Reproduce the reports

Use the [locked Python environment](../README.md#run-the-offline-demo) from the repository root. Synthetic inputs are versioned and need no provider connection.

```sh
bash scripts/reproduce_offline.sh /tmp/portfolio-offline-reports
python scripts/check_financial_examples.py /tmp/portfolio-offline-reports
```

For the market examples, use a new privately accessible directory outside the repository. The preparation script copies configurations, requests the relevant prices, verifies the declared 2024 session calendar, writes a source manifest and keeps SPY holdout bars in a separate file. It fails on incomplete requested data or a reported action in the SPY execution window. Historical replay checks each provider price slice for usable prices. If a provider is unavailable in your environment, use the offline demo.

```sh
data_dir="$(mktemp -d)/market"
export MPLBACKEND=Agg
python -m scripts.prepare_market_showcase "$data_dir"

python -m src.research "$data_dir/portfolio.json" > "$data_dir/portfolio-report.json"
python -m src.attribution_research "$data_dir/attribution.json" \
  --output "$data_dir/attribution-report.json" --artifacts-dir "$data_dir/attribution-charts"
python -m src.stress_research "$data_dir/stress.json" \
  --output "$data_dir/stress-report.json" --artifacts-dir "$data_dir/stress-charts"
python -m src.factor_research "$data_dir/factors.json" \
  --output "$data_dir/factor-report.json" --artifacts-dir "$data_dir/factor-charts"
python -m src.reverse_stress_research "$data_dir/reverse.json" \
  --output "$data_dir/reverse-report.json" --artifacts-dir "$data_dir/reverse-charts"
python -m src.reliability_research development "$data_dir/walk-forward.json" \
  --output "$data_dir/development-report.json" --plots-dir "$data_dir/reliability-charts"
python -m src.reliability_research holdout "$data_dir/walk-forward.json" \
  "$data_dir/development-report.json" "$data_dir/spy-holdout.csv" \
  --output "$data_dir/holdout-report.json"
```

## Portfolio performance and risk attribution

**Question.** Did the four-asset allocation split volatility in proportion to investment weight?

**Method.** AAPL 30%, MSFT 20%, SPY 30% and JPM 20%, all in USD. Yahoo adjusted closes start January 2, 2024. There are 251 scored returns from January 3 to December 31, 2024. The portfolio rebalances daily without costs. Attribution estimates sample covariance on the identical return panel and annualizes by 252. Use the 30-session rolling correlations and volatility to see how rolling estimates change inside the same sample.

**Result.** Cumulative return was **30.6359%**, annualized volatility **13.9584%**, maximum drawdown **−9.9108%**, and annualized Sharpe **1.9929** using a zero risk-free rate.

| Holding | Allocation | Volatility contribution |
| --- | ---: | ---: |
| AAPL | 30% | 36.93% |
| MSFT | 20% | 21.98% |
| SPY | 30% | 24.01% |
| JPM | 20% | 17.08% |

The sample estimates depend on the selected year and securities. Risk contribution is a covariance measure. Shared issuer exposures would require a holdings snapshot. [Portfolio configuration](../examples/market/portfolio.json) · [Attribution configuration](../examples/market/attribution.json)

## Historical market stress

**Question.** How would the same exposures have performed in past equity crises under two rebalancing policies?

**Method.** Each episode starts with 100,000 USD at the closing observation immediately before its first scored date. Weights are declared as of December 31, 2024 and used retrospectively. Replay uses USD adjusted closes for all four assets and a SPY benchmark. Fractional holdings, no taxes or fees. The dates run from the session after an equity-market high through a selected closing trough.

| Episode and scored dates | Provider closes incl. baseline | Buy-and-hold return | Daily rebalanced return | Buy-and-hold / rebalanced max drawdown | SPY return |
| --- | ---: | ---: | ---: | ---: | ---: |
| COVID-19, Feb 20–Mar 23, 2020 | 24 | −33.30% | −33.32% | −33.30% / −33.32% | −33.72% |
| Equity downturn, Jan 4–Oct 12, 2022 | 196 | −27.66% | −27.27% | −27.72% / −27.37% | −24.50% |
| Global financial crisis, Oct 10, 2007–Mar 9, 2009 | 356 | −54.33% | −51.00% | −57.64% / −54.45% | −55.19% |

All episodes remained unrecovered within the selected bounds. Every holding had provider coverage in each slice, including the baseline. No explicit exchange calendar was submitted for these historical slices, so the row counts do not independently verify every session. The results condition on surviving names and a later allocation. Repricing uses a vendor total-return proxy. [Scenario configuration and date rationale](../examples/market/stress.json)

## Strategy reliability

**Question.** Did a short-horizon moving-average rule chosen on prior SPY history improve on a cost-matched holding?

**Method.** Use 51 SPY sessions from January 2 to March 14, 2024, with USD open and close requested using `auto_adjust=False`. This limited window has zero provider-reported splits or distributions. It does not establish the price basis of bars outside that window. Development consumes 41 sessions through February 29. The grid tests short windows 2/3 and long windows 5/8, for 12 training attempts across the three folds and four more in the final development fit. Training rolls for 14 sessions, and each separate evaluation scores 5 sessions with independent 10,000 USD starting capital. Choose training net return, then apply the frozen parameters. The base case charges 5 bp each for fees and slippage, with 0/0 and 10/10 bp variants. The final 10 sessions, March 1–14, are scored separately.

**Result.** The strategy beat the benchmark in **0 of 3** development evaluation folds. The final 3/8 rule and the benchmark both returned **1.0718% net** in holdout, each with one trade. Warm-up closes supply indicators only. The short sample and selected interval support an illustrative chronology and cost comparison. The retrospective experiment provides no evidence of preregistration, trading skill or future performance. [Window, costs and candidates](../examples/market/walk-forward.json)

## Factor exposures and forward shocks

**Question.** What gains or losses does an estimated market and technology exposure imply under hypothetical shocks?

**Method.** Fit daily ordinary least squares over 126 sessions, July 3–December 31, 2024, with 60- and 251-session sensitivity fits and the same portfolio weights. SPY adjusted-close returns represent the market. XLK return minus SPY return represents a relative technology spread. Weight the asset slopes into portfolio betas. Apply shock × beta × 100,000 USD. The spread shock is a decimal difference in returns. The fit includes an intercept, which is excluded from instantaneous shocks.

**Result.** Base portfolio betas are **1.05298** on the market and **−0.12748** on the technology spread. A −10% market shock gives **−10,529.82 USD**. A −8% market shock and a simultaneous −4 percentage point relative technology shock give **−7,913.93 USD**. Some extreme simulated values exceed the historical fit range. SPY and XLK holdings overlap and several constituents are in the portfolio, so this is a conditional proxy model. Coefficients are unstable across windows and do not make causal claims. [Factor configuration](../examples/market/factors.json)

## Reverse-stress vulnerability frontier

**Question.** What is the smallest covariance-scaled shock that reaches each portfolio loss under named constraints?

**Method.** Use the 126-session model above, restrict market shocks to −30% through 0 and the relative technology spread to ±15 percentage points, and enforce modeled asset returns above or equal to −100%. Solve for the smallest covariance-scaled magnitude that meets each loss target, then reprice the proposed scenario. Compute alternative fits and plausible limit changes.

| Loss target | Base solution status | Shock magnitude |
| ---: | --- | ---: |
| 5% | Feasible | 5.6915 |
| 10% | Feasible | 11.3831 |
| 20% | Feasible | 22.7662 |
| 30% | Feasible | 34.7796 |

The base fit permits about a **33.50%** maximum loss. The 251-session fit permits **29.69%**, making the 30% target infeasible in that model. Limiting market decline to −20% gives a maximum of **22.97%** in the base fit. Magnitude describes the size of a scenario in the covariance geometry. It carries no probability or recurrence interpretation. [Loss limits and sensitivity configuration](../examples/market/reverse.json)

## ETF look-through and issuer stress

**Question.** Which issuers are duplicated through direct positions and funds, and how much of a shock can the available disclosure explain?

**Method.** The versioned synthetic portfolio combines two fund holdings snapshots with a direct stock. Group share classes by issuer ID, preserve each weight against the original fund denominator, then apply a −20% Alpha issuer shock with precedence over a −10% technology sector shock. Effective and publication dates are explicit in the fixture.

**Result.** Alpha Devices is **46%** of portfolio exposure and the equity issuer overlap of the two funds is **30%** by the sum of minimum disclosed issuer weights. Coverage is **79% identified equity**, **14% known non-equity**, and **7% unresolved**. The known-exposure loss is **11,100 USD** on 100,000 USD. Whole-portfolio P&L is unavailable.

Official State Street SPY and Invesco QQQ files and the SEC Form N-PORT dataset were attempted through their published endpoints. The environment's network proxy denied those requests before a usable disclosure was obtained. The project retains the clearly labeled synthetic case. For local imports, acquire licensed dated holdings, preserve effective and published dates, normalize into the existing schema, and use an as-of-appropriate issuer and security crosswalk. Document currency, provenance, coverage and reuse rights. [Fixture](../tests/fixtures/etf_v1.json) · [Import workflow](backend-api.md#local-import-of-official-etf-disclosures) · [State Street holdings](https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx) · [Invesco holdings](https://www.invesco.com/us/financial-products/etfs/holdings/main/holdings/0?audienceType=Investor&ticker=QQQ) · [SEC N-PORT](https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets)
