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
- Adjusted closes represent a research series. For future next-open execution,
  use the next tradable session's open on a documented execution price basis.
  Align share counts with splits and account for dividend entitlement and cash
  separately when using an execution ledger. Mixing adjusted and execution
  price bases or adding dividends to returns already adjusted for them can
  distort P&L. Phase 0 adds no fills or corporate-action ledger.

Phase 0 builds on PR #1's ticker alignment and metric fixes. The legacy live
script remains available through `python src/main.py`.
