# Portfolio & Risk Lab

A Python project for portfolio analytics, risk metrics, and strategy backtesting.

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
