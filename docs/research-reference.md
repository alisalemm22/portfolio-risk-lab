# Research engine reference

This reference records the conventions, commands and examples introduced in the individual phases. See the [Phase 6 research showcase](research-showcase.md) for fresh results and provenance.

## What it does

- Downloads historical market data for multiple assets
- Calculates daily and cumulative returns
- Builds a weighted portfolio and measures performance
- Computes risk metrics: volatility, Sharpe ratio, max drawdown
- Backtests a moving average crossover strategy vs buy and hold

## Setup

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 src/main.py

## Libraries

- yfinance
- pandas
- numpy
- matplotlib

## Offline research run

From the repository root, after installing the requirements:

```sh
python -m unittest discover -v
python -m src.research tests/fixtures/portfolio_v1.json
```

The runner reads local data and prints JSON with the experiment configuration,
SHA-256 of the exact CSV bytes, observed return dates, financial assumptions,
Git commit and source hashes, Python and library versions, and results.
Save the JSON along with its configuration and CSV to reproduce a run.
Snapshot paths are relative to the configuration file. Its evaluation dates are
inclusive return dates. Supply a closing observation before the start and at
least two scored returns. The snapshot must cover the requested end date.

The version-one fixture uses synthetic USD prices for AAA and BBB at 50% each.
AAA moves from 100 to 90 to 99, and BBB stays at 100. The portfolio returns are
−5% and +5%, leaving 0.95 × 1.05 = 0.9975 units of wealth. The cumulative
return is −0.25%, maximum drawdown is −5%, annualized sample volatility is
√1.26 (about 112.25%), and Sharpe is approximately zero. Two returns are
enough to verify the arithmetic, with little meaning as a risk estimate.

### Financial conventions

- The portfolio is fully invested and long-only. Target weights apply at the
  start of every close-to-close interval. This models daily rebalancing with
  fractional holdings and zero trading costs, taxes, and cash allocation.
- Volatility uses sample standard deviation scaled by √252. Sharpe uses an
  annual risk-free rate of 0% and an annualized arithmetic mean return.
  Zero volatility produces an undefined Sharpe (JSON `null`). Drawdown is
  signed and includes the starting investment as a possible high-water mark.
- Yahoo downloads explicitly request daily prices with `auto_adjust=True`.
  The analysis uses the provider's split- and dividend-adjusted closes as a
  total-return proxy. The CSV declares that same convention. Provider
  adjustments can be revised, and the CSV runner trusts the declared policy
  and currency. It does not perform currency conversion.
- Dates must be unique and ascending. Missing or invalid price cells fail
  validation. The runner does not check an exchange calendar for an entirely
  absent row, so the annualization assumption requires a complete daily
  session history.
- Adjusted closes represent a research series. For next-open execution, use
  the next tradable session's open on a documented execution price basis.
  Align share counts with splits and account for dividend entitlement and cash
  separately when using an execution ledger. Mixing adjusted and execution
  price bases or adding dividends to returns already adjusted for them can
  distort P&L.

Phase 0 builds on PR #1's ticker alignment and metric fixes. Run
`python src/main.py` for the live portfolio and SPY comparison.

## Offline strategy backtest

```sh
python -m src.strategy_research tests/fixtures/strategy_v1.json
```

The strategy runner uses a single asset's local `Date,Open,Close` snapshot and
prints the signals, trade ledgers, daily equity, and strategy and benchmark
metrics as JSON. The configuration records the experiment's dates, currency,
price basis, optional strategy windows, and execution settings. The report also
records the data hash, code revision and source hashes, and runtime versions.
The live portfolio script uses adjusted closes. The strategy example runs
separately so its execution uses a single declared price basis.

Set `snapshot` (a path relative to the configuration), `ticker`, `currency`,
and `price_basis` (`unadjusted_no_corporate_actions`). Optional settings are
`short_window`, `long_window`, `starting_capital`, `fee_bps`,
`slippage_bps`, and inclusive session boundaries `start` and `end`.
Supply at least two scored sessions after warm-up.

### Signal timing and accounting

- The moving averages use prices through the current session's close,
  including that close. The defaults are 20 and 50 sessions. A short average
  strictly above the long average targets a fully invested position.
  A tie or lower short average targets cash.
- Warm-up requires a full long window before the first scored session. With
  no explicit start, scoring begins on the session after the first complete
  signal. Both accounts start in cash and use the same evaluation dates.
  The benchmark submits a buy target before the first evaluation open and
  holds from its first available fill.
- At each evaluated open, the strategy uses the immediately preceding
  session's close target. A missing open causes no fill. The most recent
  close target controls the next attempt, so a reversal can cancel a
  deferred trade. The final close can generate a target but has no later
  open in the run. Any position still held is marked at the last close,
  with no forced sale or exit fee.
- An entry buys fractional shares with the available cash after allowing
  for fees. An exit sells the full position. An adverse slippage rate raises
  buys above the reference open and lowers sells below it. Fees are charged
  on filled notional. Both settings use basis points, where 100 bps is 1%.
  Starting capital defaults to 10,000 currency units. Fees and slippage
  default to zero. Idle cash earns zero.
- Net returns and risk metrics use daily closing equity after costs, with
  starting capital as the first return's base. Gross return comes from a
  separate run with the same targets and zero costs. This lets share sizing
  reflect the capital actually available in each case. Turnover sums each
  trade's reference-open notional divided by pre-trade equity at that open.
  Trade count includes fills. Trading costs sum fees and slippage in
  currency units, so the total need not equal the ending wealth difference
  between gross and net runs.

### Hand-check the fixture

The fixture uses 2/3-session averages, $1,224.12 of cash, and 100 bps each of
fees and slippage. The January 4 close triggers a buy for January 5.
The reference open is $120. The slippage-adjusted fill is $121.20, so ten
shares plus a $12.12 fee use the full starting capital. The January 5 close
triggers a sale at the January 8 open of $80. The slipped fill is $79.20
with a $7.92 fee, leaving $784.08. Buy-and-hold buys the same ten shares and
marks them at the final $140 close, leaving $1,400.00. The strategy's final
close signals another buy after its evaluation has ended.

| Result | Crossover | Buy-and-hold |
|---|---:|---:|
| Gross return | −33.33% | 16.67% |
| Net return | −35.95% | 14.37% |
| Max drawdown (net) | −42.82% | −42.82% |
| Trades | 2 | 1 |
| Trading costs | $40.04 | $24.12 |

The three scored sessions verify the accounting. They are too few to draw
conclusions from annualized volatility or Sharpe.

### Execution limits

Use controlled single-currency bars with unadjusted open and close prices and
no splits or dividends. The runner checks the declared price basis and trusts
the provenance of the file. It has no corporate-action ledger, FX conversion,
liquidity model, order book, or exchange calendar. A missing close is rejected,
and unavailable opens must be represented by a blank cell. Whole missing
sessions cannot be detected from the file alone. Daily opens plus deterministic
slippage give a transparent fill estimate. They cannot establish actual
execution quality.

## Walk-forward strategy reliability

Run development first and save its report. The separate holdout command
verifies that the development report still matches the configuration, data,
and code before scoring the reserved snapshot.

```sh
python -m src.reliability_research development tests/fixtures/reliability_v1.json \
  --output /tmp/development.json --plots-dir /tmp/reliability-plots
python -m src.reliability_research holdout tests/fixtures/reliability_v1.json \
  /tmp/development.json tests/fixtures/reliability_v1_holdout.csv \
  --output /tmp/holdout.json
```

### How selection and evaluation work

- Set the short/long window grids, training and evaluation sizes, final
  holdout dates and size, and selection objective before running. All sizes are in
  sessions. Windows must be positive integers and the short window must be
  smaller than the long window. Every valid pair is retained in the training
  table, including losing and unscorable candidates.
- Leave enough history before the first scored training row for the longest
  candidate window. Every candidate starts scoring on the same date. At each
  boundary the earlier closes are available for calculating moving averages.
  Their returns and positions are excluded from the new account.
- A rolling window uses the latest fixed number of training sessions. An
  expanding window starts training at the original training start and adds
  past sessions each fold. New evaluation blocks are adjacent and disjoint.
  Earlier evaluation blocks may be used for later selection after those
  observations become historical. A partial block at the end of development
  is excluded from the fold results and can still enter the final refit.
- The objective maximizes training net return or Sharpe. An undefined Sharpe
  cannot win under the Sharpe objective. If every candidate's Sharpe is
  undefined, the run fails explicitly. Exact ties prefer the smaller short
  window, then the smaller long window.
- A training selection is frozen before evaluating its next block. Each
  training candidate, out-of-sample fold, and benchmark starts in cash with
  the same configured capital. Phase 1A's next-open fills and last-close
  valuation still apply. Results across these independently reset accounts
  should be compared by fold. They cannot be compounded as if they were
  one continuously invested account.
- After development, the chosen training mode determines the final refit's
  window ending on the last development session. Only that frozen pair is
  scored on the final holdout. Keep the holdout file sealed until the
  configuration and development report are saved. The command boundary
  prevents the code from using holdout prices during selection. It cannot
  prevent someone from inspecting the holdout and editing the experiment.

### Reading the report

Candidate rows include training net return, Sharpe, drawdown, turnover,
trades, and trading costs. The heatmaps visualize training scores by short
and long window. The evaluation chart compares the selected strategy with
buy-and-hold for each independent fold. The JSON contains the exact source
and data hashes, window dates, selections, and benchmark metrics.

Look at how often the strategy beats the benchmark, whether the same windows
keep winning, and how far evaluation performance drops versus training.
The report includes evaluation-minus-training net return and Sharpe.
Raw return differences can reflect unequal block lengths. The report also
compares benchmark-relative geometric growth per session to put differently
sized windows on a common scale. Candidate attempt counts include each pair
scored in each fold and in the final refit. Fee and slippage scenarios rerun
the frozen pair and benchmark at each configured cost, with no reselection.

These are diagnostics. Deterioration can reflect selection bias, market
changes, or ordinary variation. A handful of folds and one holdout do not
provide statistical proof or a forecast. Trial counts describe one run and
exclude grids or configurations tried elsewhere.

The example uses synthetic, single-currency bars without corporate actions.
Eight valid pairs across three folds and one final refit produce 32 training
attempts. The strategy beats buy-and-hold in one development fold and ties
it in another. The final refit selects a 2/3-session crossover that returned
374.66% on its training window. On the reserved March 12–21, 2024 holdout it
loses 62.55%, while buy-and-hold gains 3.55%. These deliberately large
synthetic moves expose the gap between training and unseen performance.

Credible real-market research needs documented opening and closing price
bases, split and dividend processing, session calendars and data gap checks,
reliable benchmark total returns, and point-in-time symbol or universe
records when applicable. Measured spreads, liquidity, and market impact
would improve execution cost estimates beyond the fixed-bps scenarios.

## Risk Attribution X-Ray

```sh
out=$(mktemp -d)
python -m src.attribution_research tests/fixtures/attribution_v1.json \
  --output "$out/report.json" --artifacts-dir "$out/charts"
```

The input CSV has a `Date` column followed by one adjusted close per weighted
ticker. The configuration declares the local `snapshot`, `weights`,
`currency`, `price_adjustment`, inclusive `as_of` date,
`estimation_window`, and `rolling_window`. The optional
`correlation_threshold` defaults to 0.8, and `provenance` records source
details. The runner writes JSON with observed dates, data and source hashes,
versions, assumptions, and results. The artifact folder contains CSV tables
and charts for risk contributions, correlations, rolling risk, and concentration.

### How to read the results

- The long-only portfolio is fully invested at fixed target weights for
  each daily return. The daily covariance matrix uses aligned simple
  close-to-close returns and divides by the number of observations minus
  one. Volatility and its contributions scale by √252.
- The estimation window ends at the last observed return at or before the
  as-of date. Rolling points use their own trailing windows and first appear
  once a full window is available. Dates must be unique and ascending.
- With weights **w** and daily covariance **Σ**, annualized volatility is
  **√252 × √(wᵀΣw)**. The marginal contribution estimates how volatility
  responds to changing a weight while holding the other weights fixed.
  Multiplying the marginal by the asset's weight gives its component.
  Dividing the component by total volatility gives its signed share of
  risk. Components reconcile within an absolute tolerance of 1e-12 plus a
  relative tolerance of 1e-10.
- An asset can contribute negative risk by offsetting the portfolio.
  Individual signed shares can exceed 100% and still sum to 100%.
  Marginal, component, and percentage contributions are undefined at zero
  portfolio volatility and serialize as JSON `null`. Volatility within
  32 machine epsilons of the allocation-weighted asset volatility scale
  is treated as numerically zero. Correlations involving constant returns
  are likewise undefined. The threshold screen flags positive pairs at or
  above the threshold, allowing 1e-12 of rounding at the boundary. The full
  table includes negative correlations.
- Allocation concentration measures how weights are distributed. HHI sums
  squared weight fractions on a 0–1 scale. Its reciprocal gives the
  effective number of equally weighted holdings. Statistical risk depends
  on how the positions move together. Neither calculation identifies
  underlying issuer exposure inside funds such as SPY.

### Hand-check the fixture

AAA and CCC alternate +10% and −10% returns, while BBB alternates −5% and
+5%. With weights 25%, 50%, and 25%, the portfolio alternates +2.5% and
−2.5%. Its four-session sample variance is 4 × 0.025² / 3. Multiply by
252 and take the square root to get **45.83%** annualized volatility.
AAA and CCC each contribute **+100%** of portfolio volatility and BBB
contributes **−100%**, which sums to **100%**. AAA and CCC have correlation
+1, and both have correlation −1 with BBB. HHI is 0.375, so effective
holdings are about 2.67. These synthetic swings verify the formulas.

### Dated market example and limits

The market demo uses USD adjusted closes from Yahoo Finance via
`yfinance` for AAPL, MSFT, SPY, and JPM at 30%, 20%, 30%, and 20%.
Request January 1, 2024 through January 1, 2025 (exclusive) and use
December 31, 2024 as the analysis date. The verified download contained
252 closes and 251 returns. With a 251-return estimation window and a
30-return rolling window, annualized portfolio volatility was 13.96%.
AAPL contributed 36.93% of volatility at a 30% allocation.
To repeat the analysis, retrieve and save adjusted closes separately, point
a copy of the fixture configuration at the snapshot, and record the
retrieval date, source, field, and actual coverage in
`provenance`. Raw market data is not bundled. Check Yahoo and exchange
terms before reuse or redistribution. Provider adjustments can be revised.

Missing prices on observed dates are rejected. Without an exchange calendar,
a wholly absent session can go undetected. The tool assumes a common
currency and performs no FX conversion. Historical volatility and
correlations depend on the sample and can change. This adjusted-close
analysis says nothing about corporate-action accounting in the open-price
execution simulator.

## Historical scenario replay

```sh
out=$(mktemp -d)
python -m src.stress_research tests/fixtures/stress_v1.json \
  --output "$out/report.json" --artifacts-dir "$out/charts"
```

The configuration supplies a local adjusted-close snapshot, weights,
initial capital, currency, an exposure as-of date, and named scenarios
with inclusive start and end sessions and descriptions. Optionally select
`buy_and_hold`, `daily_rebalanced`, or both, and name a buy-and-hold
benchmark ticker in the same snapshot. Every scenario resets capital, and
each policy and benchmark in that scenario scores the same dates.

The exposure as-of date labels the portfolio being replayed. A December
2024 allocation tested against 2008 measures what that specified exposure
would have done in the earlier window. Reconstructing an actual investor
requires historical positions, trade and cash-flow records, and securities
that were available at the time. A portfolio chosen from today's surviving
assets can give a different picture from a point-in-time portfolio.

### Policy and accounting

- Both scenario endpoints require an observed close. Capital is marked
  at the previous observed close so the first scored return compares
  consecutive prices and a first-day loss counts toward drawdown. A replay
  rejects missing ticker coverage or a missing price on any included row.
  Without an exchange calendar, a wholly absent row can still go undetected.
- **Buy-and-hold** invests the target amounts at the baseline and keeps
  each holding as its value drifts. Asset P&L is ending value less initial
  value. **Daily rebalancing** resets weights before each scored
  close-to-close interval. Each asset earns that interval's return on its
  opening allocation in currency units. Those daily gains and losses add
  up to scenario asset P&L. Ending weights are the marked exposures at the
  final close before any further rebalance.
- The report reconciles asset P&L to the account's ending value less
  starting capital. Its tolerance is 1e-10 times starting capital plus
  1e-10 times absolute portfolio P&L. Loss contributors are negative asset
  P&L amounts listed worst first.
- Cumulative return compares the last close to invested capital. Maximum
  drawdown compares a trough to its previous peak, including the baseline.
  In a tie, the earliest deepest trough and latest preceding tied peak
  are used. Recovery is the first later close within 1e-12 of the peak
  in relative terms or above it. The report counts both peak-to-recovery
  and trough-to-recovery sessions. If recovery is outside the configured
  window, the account is marked unrecovered. The same tolerance ignores
  drawdowns caused only by numerical rounding.

The snapshot uses one currency and a consistent split- and dividend-adjusted
close series as a total-return proxy. In effect, dividend adjustments are
reflected in returns rather than separately booked as cash. The model
assumes fractional holdings, no FX conversion, no execution costs or tax,
and no external cash flows. It does not simulate orders or fills.

### Check the synthetic and market examples

The synthetic fixture starts each scenario with $10,000 and allocates
60% to AAA and 40% to BBB. In the first window, AAA loses 20% and BBB
gains 10% on day one. The portfolio falls to $9,200, an 8% drawdown.
Both prices then return to their starting levels. Buy-and-hold returns to
$10,000, and rebalancing the $9,200 into $5,520 and $3,680 before the next
return leaves about $10,245.45. Both recover the baseline. The second
window ends before the later recovery and records an unrecovered drawdown.

The market demonstration applies the December 31, 2024 AAPL/MSFT/SPY/JPM
exposures at 30%/20%/30%/20%, with SPY as the benchmark and a $100,000
starting account. Its dates reference broad US equity closing highs and
lows. Portfolio peaks and troughs are calculated separately.

| Scenario | First–last scored dates | Baseline close | Price rows including baseline |
|---|---|---|---:|
| COVID-19 crash | 2020-02-20 to 2020-03-23 | 2020-02-19 | 24 |
| 2022 sell-off | 2022-01-04 to 2022-10-12 | 2022-01-03 | 196 |
| Global financial crisis | 2007-10-10 to 2009-03-09 | 2007-10-09 | 356 |

Yahoo Finance via yfinance supplied USD adjusted closes for every selected
asset on the returned rows. No assets were substituted or reweighted.
Download and save provider snapshots separately and record the retrieval
time, coverage, price adjustment, and source in `provenance`. Check
provider and exchange terms before redistributing. Raw provider prices are
not bundled. The report includes the snapshot hash, code and dependency
versions, exact observed dates, metrics, and assumptions.

The [integration preflight](integration-preflight.md) records the
stacked PR dependencies and proposed merge and retarget sequence.

## Factor models and hypothetical shocks

```sh
out=$(mktemp -d)
python -m src.factor_research tests/fixtures/factor_v1.json \
  --output "$out/report.json" --artifacts-dir "$out/tables"
```

The factor runner reads two local CSVs with a `Date` column and one asset or
factor per remaining column. Configure the as-of date, the number of
estimation observations, the named factor units, the portfolio weights,
starting capital and currency, and the scenarios. Alternative estimation
windows use the same cutoff and shocks. The report records the data and
source hashes, financial settings, fitted dates, and software versions.

### Observations and coverage

- Use aligned daily simple asset returns in a common currency. For this
  demonstration they are adjusted-close returns. A `decimal_return` factor
  uses 0.01 for 1%. A `basis_points_change` factor uses 25 for a rise of
  25 basis points, or 0.25 percentage points in the rate. A beta maps one
  unit of its own factor into decimal asset return. Covariance uses the
  native daily units of the two factors and divides by observations minus
  one. Correlation is unitless.
- Date labels represent observations assumed available by that close. Use
  publication-aware timestamps or lag the series appropriately if a rate,
  economic release, or revised record was unavailable then. The runner
  does not infer publication lags. It excludes data after the as-of date
  and requires aligned dates, with no zero filling or forward filling.
- Research configuration and saved reliability reports reject duplicate
  JSON keys and non-finite JSON numbers. Research experiments can supply
  a config-relative `session_calendar` CSV with one `Date` column
  listing the expected sessions. Coverage checks compare observed dates
  with the supplied schedule, so weekends and holidays absent from the
  calendar are allowed. The report records validated or unverified coverage.
  Use a complete, independently maintained calendar for the relevant
  market and date range. Include sessions that bracket the requested
  dates when a bound falls on a nontrading day. Matching two price files
  alone cannot detect a session missing from both.

### Fit and shock conventions

Ordinary least squares estimates how each asset moved with all specified
factors at once. The model includes a daily intercept and reports daily
residual volatility using `n − k − 1` residual degrees of freedom. R-squared
is undefined for a constant asset. Coefficient standard errors are classical
OLS estimates, which assume errors of constant variance and no serial
correlation for inference. They are not robust to changing volatility or
dependence. The solver standardizes factors for numerical rank checks,
then converts coefficients back to their reported units. Constant or
rank-deficient factors fail explicitly. The condition number and variance
inflation factors flag potentially unstable fits at thresholds 30 and 10,
respectively. Portfolio betas are weighted sums of the asset betas.

A shock is a signed change in its declared unit. Missing shock entries mean
zero. The incremental return is **beta × shock**, summed across factors.
The intercept and residual remain outside incremental P&L. The engine
applies these linear shocks over one period, with no compounding, trading
costs, or currency conversion. It reconciles asset and factor dollar
contributions separately to portfolio P&L. Nonzero shocks outside the
historical marginal ranges are flagged, as are implied asset losses beyond
100% and nonpositive ending equity. The engine returns the unaltered model
outputs, including extrapolations. Being within each factor's historical
range provides no guarantee that their joint move is plausible.

The window comparison shows how beta and hypothetical P&L change as the
estimation sample changes. The stability screen flags sign reversals or
a range greater than 50% of the largest absolute beta across the tested
windows, ignoring changes at the numerical zero tolerance. This is a
descriptive screen. Correlated factors can make it hard to isolate
one exposure from another. Changing regimes and omitted variables can also
change coefficients. A scenario is conditional on its model and shocks.
It does not establish a probability, forecast, or guaranteed loss.

### Synthetic and market examples

The fixture weights AAA and BBB at 60% and 40%. The known portfolio
betas are 0.88 to the market, 0.20 to technology, and −0.00008 of
asset return per basis point for rates. On $100,000, a 10% market drop
contributes −$8,800. A joint −8% market, −12% technology, and +25 bp
rate move contributes −$7,040, −$2,400, and −$200, for a **$9,640 loss**.
A zero shock gives zero P&L despite the fitted intercepts. The companion
configuration `tests/fixtures/factor_v1_rank_deficient.json` is expected
to fail because its factor coefficients cannot be identified separately.

The dated market example uses the existing AAPL/MSFT/SPY/JPM weights and
USD adjusted closes from Yahoo Finance via yfinance. The download for
January 1, 2024 through January 1, 2025 (exclusive) returned 252 closes
and 251 aligned returns. The December 31, 2024 fit uses 126 sessions,
compared with 60 and 251. SPY represents broad equities and XLK minus
SPY represents technology's relative move. Subtracting the market makes
the technology shock easier to interpret but does not make the series
uncorrelated. SPY is also a holding, so its own market exposure is
mechanical in this specification. This deliberately small specification
leaves rate and financial-sector exposures unexplained.

On a $100,000 portfolio, the 126-session fit estimates approximately
−$10,529.78 for a −10% market shock, and −$7,913.91 for a joint −8%
market and −4-point technology-relative shock. Both extrapolate beyond
the fitted observations. The 126-session technology beta was −0.1275
and the 251-session estimate was close to zero. Market calendar coverage
was unverified. Raw inputs are kept outside GitHub. To reproduce the
market experiment, save aligned adjusted-close returns for the stocks
and compute the two factor series as described. Record ticker mappings,
adjustment settings, coverage, and retrieval time. Check provider and
exchange terms before redistributing.

## Constrained reverse stress

```sh
out=$(mktemp -d)
python -m src.reverse_stress_research tests/fixtures/reverse_stress_v1.json \
  --output "$out/report.json" --artifacts-dir "$out/charts"
```

The runner uses the same paired asset returns, factor observations, weights,
as-of date, capital, and optional session calendar as the factor experiment.
Supply positive `target_losses` as objects with `value` and `unit`.
Use `fraction` for 0.10 of capital or `currency` for a monetary loss
such as 10,000. A target must be at most 100% of capital. In
`factor_bounds`, state each factor's native `unit` and optional
`min`, `max`, `fixed`, and `direction` (`both`, `nonpositive`,
`nonnegative`, or `unchanged`). By default, a decimal factor has
`kind: "absolute_return"` and a −100% floor. Declare
`kind: "relative_spread"` for a decimal difference such as XLK minus SPY.
A spread has no intrinsic −100% floor. A basis-point factor uses
`kind: "rate_change"`. All modeled individual asset returns have a
−100% floor in the constrained solution.

### Formulation and verification

Let **z** be native shocks divided by their fitted daily standard
deviations, **C** the fitted factor correlation matrix, **g** portfolio
betas multiplied by factor standard deviations, and **B** the asset
beta matrix with the same column scaling. For loss fraction **L**, solve

```text
minimize    ½ zᵀ C⁻¹ z
subject to  gᵀ z ≤ −L,  Bz ≥ −1,  and the standardized factor bounds
```

The reported magnitude is **√(zᵀ C⁻¹ z)**. Rescaling a factor and its
bounds to equivalent units leaves the objective unchanged.
The analytical reference removes all constraints except the
loss target, giving **z = −L Cg / (gᵀ Cg)** for nonzero exposure.
It can imply implausible shocks or impossible asset losses. The
independent covariance comparison preserves each factor's variance and
uses the identity for **C**.

SciPy is used in two ways. HiGHS solves a separate linear program for the
maximum modeled loss. SLSQP then minimizes the smooth quadratic with an
analytical gradient and linear constraints. A feasible point is checked
again in standardized coordinates and for asset return floors. The
gradient is checked against the cone of binding constraint normals to
verify first-order optimality. The solver then reprices the scenario
with the Phase 3A forward engine, which reconciles the asset and factor
dollar contributions. An infeasible target has no solution under the
configured constraints. A numerical or validation failure is a separate
status.

The covariance check uses standardized symmetry tolerance 1e-10 and
rejects deficient rank, nonpositive eigenvalues, and condition numbers
above 1e8. There is no pseudoinverse or regularization fallback.
The bound and asset checks use 1e-8 absolute tolerance. Loss tolerance
is the smaller of 1e-8 return fraction and one millionth of the target.
The relative stationarity residual limit is 2e-5, and the report records
solver tolerances, iterations, and statuses. Tiny exposures are flagged.
Extreme scaling can still exceed numerical precision.

### Reading the examples

The single-factor fixture reaches 10% loss with an exact −10% factor
shock and magnitude √30. At a 60% target the unconstrained one-factor
shock would imply an asset return of −120%. The constrained maximum
is 50%. The main three-factor fixture reaches 5%, 10%, and 20%.
At 20%, the market shock binds at −8% and the rate shock at +50 bp,
leaving the technology factor at approximately −62.8%. Its 21.44%
maximum makes 30% infeasible under the primary bounds.

The dated market example uses the same 2024 USD adjusted-close snapshot
and AAPL/MSFT/SPY/JPM weights as the forward example. It compares 5%, 10%,
20%, and 30% loss targets with market declines limited to 30% and
technology-relative shocks limited to ±15 percentage points. These
limits define an illustrative envelope of shocks. A second run limits
the market decline to 20%, and a third rules out relative technology
outperformance. The primary 126-session fit can reach all four targets,
but the 251-session alternative caps modeled loss below 30%. Session
coverage was checked against a supplied calendar based on 2024 scheduled
NYSE closures. The inputs remain outside GitHub. The report records
the price basis, coverage, provenance, and snapshot hashes.

The sensitivity report flags status changes or shock moves of at least
half a primary-window standard deviation. This threshold is descriptive.
The vulnerability frontier depends on the chosen betas, covariance, loss
target, and constraints. Its distance does not imply a probability,
frequency, or return period. No liquidity, nonlinear repricing, or
multi-period feedback is modeled. A dedicated convex QP solver or
active-set enumeration for small problems are possible alternatives to
SLSQP. The analytical solution stays useful as an unconstrained check.

## ETF look-through and hidden exposure

```sh
out=$(mktemp -d)
python -m src.etf_research tests/fixtures/etf_v1.json \
  --output "$out/report.json" --artifacts-dir "$out/charts"
```

The config declares decimal `weights` by stable security ID, a
`securities` directory, and the `as_of` date. An optional local
`holdings_snapshot` supports ETF expansion. Direct holdings can run
without one. Optional settings include `max_depth` (default 4 fund layers),
`max_age_days` (default 90 calendar days), `currency`, and `provenance`.
The strict reader rejects duplicate JSON keys and non-finite numbers.
The report hashes the exact configuration and snapshot bytes and records
the selected dates, sources, code revision, source hashes, and dependency
versions.

### Snapshot and identity contract

The holdings CSV fields are:

```text
fund_id,fund_ticker,security_id,ticker,issuer_id,issuer_name,security_type,weight,sector,industry,effective_date,publication_date,source,provenance
```

Use a stable identifier or a maintained crosswalk for the fund, security,
and issuer. Tickers are display labels and can be reused by unrelated
companies. Two classes with distinct security IDs and the same issuer ID
are counted as one issuer. Match taxonomy and identity labels consistently
across the supplied directory and snapshots. Duplicate underlying security
rows within a snapshot and contradictory canonical metadata are rejected.
Supply decimal weights on the whole-fund denominator, with 0.25 meaning
25%. Sector and industry fields may be omitted. Unknown issuer mappings
remain unresolved.

The engine chooses one full release per fund, selecting the latest
effective date and then the latest eligible publication for that date.
Both dates must be on or before the analysis date. A stale release stays
unresolved, and rows from different releases are never stitched together.
By default, an unknown publication date is ineligible. Enabling
`allow_unknown_publication` allows such a release but marks the report
as lacking verified publication timing if it uses one. Same-day disclosures
are assumed available by the end of that date. Direct portfolio positions
and the identifier crosswalk are supplied by the user. The tool does not
independently certify them as historical records.

### Accounting and interpretation

- Look-through multiplies the weight along each path. A 40% portfolio
  holding in a fund with 50% exposure to one issuer adds 20 percentage
  points to the portfolio's issuer exposure. Direct stock and all held
  fund contributions then add by issuer. Subfund exposures are attributed
  to the portfolio's held root fund. Cycles, depth limits, undisclosed
  weights, and unavailable snapshots keep their allocation as unresolved.
- Cash, bonds, and other known non-equity holdings reconcile separately.
  Derivatives, shorts, leveraged products, and unknown securities are
  unsupported. A snapshot with negative holding weights makes the entire
  fund unresolved because a net long/short disclosure cannot be treated
  as long-only allocation. Positive weights above 100% are rejected unless
  that fund is already classified as unsupported. Incomplete snapshots
  retain their original weights. Identified equity, known non-equity, and
  unresolved allocations reconcile within 1e-9 of the original allocation.
- Weighted issuer overlap is the sum of the smaller of the two fund
  weights for each shared issuer. Fund weights remain on their original
  denominators, so cash and unresolved weights do not inflate overlap.
  Partial disclosures yield an observed lower bound, and unavailable
  disclosures yield a blank matrix cell. A zero from a partial pair is
  only zero observed overlap. Exact overlap here refers to the disclosed
  equity allocation, so cash can keep even a fund's self-overlap below 100%.
- Ticker concentration uses the original portfolio positions. Issuer
  concentration shows the largest, top-five and top-ten exposures and
  HHI on the original portfolio denominator. When allocation is unresolved,
  the observed issuer values are lower bounds. Exact effective issuer
  count is omitted unless all portfolio capital is identified as equity.
  Sector and industry report identified equity only and show unclassified
  amounts separately. This is allocation concentration. Volatility
  contributors still come from Phase 2A.
- Optional `scenarios` declare `name`, `initial_capital`, and
  issuer or sector shock maps in decimal return units. Each issuer
  receives one shock and an issuer-specific rate takes precedence over
  a sector rate. Known non-equity is unaffected. The default minimum
  known coverage is 90%, including known non-equity. A sector scenario
  treats unidentified sectors as unmodeled unless a specific issuer
  override applies. Results report P&L for the known holdings and withhold
  whole-portfolio P&L and ending value when unmodeled exposure remains.
  These simple conditional equity moves leave the fitted factor and reverse
  stress engines unchanged.

### Verified fixture and market data limits

In the main synthetic fixture, the largest original position is **40%**.
Alpha is **46%** after look-through, made up of 20% direct and 26% through
funds. A 40% stake in Broad contributes 20 points through two Alpha share
classes. A 30% stake in Tech contributes another 6 points through Alpha
positions. Identified equity, cash, and unresolved allocation are
**79%, 14%, and 7%**. Broad and Tech share at least **30%** in observed
issuer weights. The shock example produces **−$11,100** on identified
holdings with 7% unmodeled. The direct-only fixture reconciles two share
classes to one 100% issuer exposure and a −$1,000 loss on a $10,000 account
under a −10% issuer shock.

The State Street SPY holdings workbook, Invesco QQQ holdings, SEC EDGAR
submissions, and SEC Form N-PORT endpoints were inaccessible in the
configured Cloud environment. The proxy denied the requests before a
provider response, so holdings, effective and publication dates, coverage,
and redistribution permissions could not be verified. There are no
market holdings in the fixtures and no Apple, Microsoft, JPMorgan, or
SPY/QQQ market overlap estimates. Use an issuer release or a documented
regulatory filing and a validated issuer crosswalk to repeat either demo
once a dated, permitted snapshot is available.

## Application backend

Run `python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000` after
installing `requirements-lock.txt` with Python 3.12. The versioned API exposes
all research engines with strict, in-memory JSON inputs and bundled synthetic
examples. See the [backend handover](backend-api.md) for setup, endpoint
examples, supported data imports, validation limits, and the signed holdout
protocol.

## Interactive research dashboard

Phase 5B adds a Streamlit and Plotly workspace for every research engine.
The dashboard uses the existing FastAPI endpoints and starts with a
bundled synthetic portfolio. For startup commands, CSV and JSON formats,
verified screenshots, and browser smoke instructions, see the
[dashboard handover](dashboard.md).

## Containerized local demonstration

Phase 5C packages the existing FastAPI and Streamlit services as restricted,
non-root containers. With Docker Compose installed, run
`docker compose up --build --wait` and open `http://127.0.0.1:8501`.
The research API stays on a private network. The
[deployment guide](deployment.md) covers persistent signing keys,
controlled access, resource limits, and reproducibility checks.
