# Exercises and technical interviews

Use a new local branch or copies of fixture files in a temporary directory. Write down expected behavior and assumptions before running. Compare the full JSON for input hashes and evaluated dates, then compare the financial fields separately.

## Code-tracing exercises

1. Put a breakpoint in [`align_portfolio_inputs`](../../src/portfolio.py). Inspect the columns and the weight Series before and after reversing the fixture's ticker order. Explain why rows with a missing holding are an error even if the weights add to one.
2. Trace January 4–8 through [`moving_average_signals`](../../src/strategy.py) and [`simulate_execution`](../../src/backtest.py). Make a ledger with close, two means, target, open, fill, fee and shares. Reconcile the fixture to 784.08 USD.
3. Inspect the first fold in a [reliability report](../../src/reliability_research.py). Find its training end, evaluation start and winner. Trace the freeze through [`_freeze_signature`](../../src/api/strategies.py). Identify which values a request edit changes and where held-out observations first enter.
4. Reproduce the signed component volatility of BBB by hand from [the four-row fixture](../../tests/fixtures/attribution_v1.csv). Follow how the same number is rendered in [the risk dashboard](../../src/dashboard/market_pages.py). Check that the sign follows the economic contribution.
5. Find the [reverse-stress feasibility pass](../../src/reverse_stress.py). Trace the raw factor bound to standardized coordinates and the solution back to currency P&L. Use [the factor fixture](../../tests/fixtures/factor_v1.json) to hand-check the forward result.
6. Follow one [ETF holding](../../tests/fixtures/etf_v1_holdings.csv) from fund weight through issuer grouping into the shock. Locate the report flag that makes complete P&L unavailable. Check the data hash and assumptions in a JSON export.
7. Run the [worker cleanup tests](../../tests/test_api_operations.py), then read [the operational logs](../deployment.md#health-and-troubleshooting) from a controlled demo. Identify what the request ID can correlate and which information stays private.

## Modification exercises

| Try in a local scratch copy | Expected result |
| --- | --- |
| Remove the opening price on January 5 of the execution fixture. | The simulator skips that opening fill. Explain how the next available opening input and newest preceding signal affect the ledger. |
| Raise transaction fees from 5 to 10 bp in a completed market reliability configuration and regenerate development. | The new request must create a new freeze. Costs cannot improve a fixed set of trades in this cost model. The selected rule may change because training rankings can change. |
| Limit the risk sample to an earlier as-of date, then perturb a subsequent row. | The earlier estimate remains the same when the declared estimation history is sufficient. The full input hash can change. |
| Remove the price baseline immediately before a historical crisis while keeping an explicit expected calendar that includes it. | The run rejects the boundary or flags missing calendar coverage rather than treating a multi-session move as a normal daily return. |
| Cap the factor market shock to −20% in the market reverse case. | The reachable loss falls to approximately 22.97%, and the 30% case remains infeasible under that bound. |
| Mark an ETF disclosure as published after the as-of date. | The snapshot is unavailable for point-in-time analysis, reducing identified coverage. Look for how the shock result changes as coverage falls. |
| Rotate a key in a dedicated container lab and try a pre-rotation freeze. | Authenticated analysis with the old key fails. Regenerate development before scoring. The local demo uses a disposable key. |

## Interview questions with model answers

**Why is the total return after down 5% and up 5% negative?** The second increase applies to a smaller balance. The wealth product is .95 × 1.05 = .9975, so cumulative return is −.25%. The highest wealth before the first fall was 1, and the maximum drawdown is −5%.

**Why must weights be keyed by ticker and returns be dated?** Keys preserve which exposure belongs to which asset. Dates ensure all assets and factors describe the same session. A numerical array alone cannot detect switched assets or mismatched periods.

**What prevents look-ahead in the strategy?** A signal uses known closes through its date, and its first eligible fill is at a later open. Warm-up extends the information history without entering the scored return path. Training ends before evaluation starts, and the holdout is excluded from candidate selection.

**Why can a risk contribution be negative?** If an asset's return covaries negatively with the portfolio, increasing its exposure by a small amount can reduce portfolio volatility. Its weight times that negative marginal contribution remains negative. Components sum to total volatility.

**How do the two historical allocation policies differ?** Buy-and-hold keeps initial fractional holdings and their weights drift with prices. Daily rebalancing allocates the current equity to target weights before each day's returns. P&L sums daily sleeve gains and losses without counting rebalancing transfers.

**How do you read a negative rate beta?** With a factor measured in basis points, the slope gives decimal asset return change per basis point. A beta of −.00008 and a +25 bp shock produce −.002, which is −0.20%, before other shocks. Converting 25 into .0025 without changing the slope would mix units.

**What does an infeasible reverse stress result mean?** Under the specific model and constraints, even the maximum reachable loss misses that target. A solver failure leaves no equivalent certificate. The covariance-scaled magnitude ranks geometric distances and does not imply event frequency.

**How do you represent missing holdings in an issuer shock?** Report the unmodeled share and P&L on identified holdings. Keep the original weight denominator and the issuer-versus-sector precedence. Whole-portfolio P&L is unavailable if some exposure cannot be priced under the model.

**Why does an HTTP timeout need a process boundary for analysis?** A timeout stops the wait. The numerical calculation can continue in a native library. The server terminates and reaps the child before releasing that capacity and tests confirm that later requests can run.

**What evidence supports the dashboard and deployment claims?** A direct-engine comparison checks the API result, unit tests enforce the schema and browser tests exercise the same demo with real containers and downloads. CI checks private networking and actual resource limits. The security report separately states remaining advisories and the intended access model. [Release evidence](../release-1.0.md)
