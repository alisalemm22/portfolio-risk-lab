# Glossary

| Term | Meaning here |
| --- | --- |
| Adjusted close | A provider-transformed close intended to account for splits and distributions when comparing prices over time. Used as a total-return proxy. |
| Admission control | A service decision to accept a request or reject it under a documented capacity or rate rule before doing expensive work. |
| Annualization | Expressing a daily sample measure per year under an assumption such as 252 sessions. Volatility scales by the square root of 252 in the project. |
| As-of date | The last date whose observations or already-published information may enter the calculation. |
| Basis point | One hundredth of a percentage point. 25 bp is .25 percentage points, or .0025 as a decimal fraction. |
| Benchmark | A reference holding or strategy simulated with comparable dates and assumptions. |
| Beta | A fitted slope. It measures the return response per unit of a factor. |
| Cash and fractional shares | The two balances used in the strategy account. Shares can be noninteger so modeled capital can be fully invested. |
| cgroup | A Linux control group that can enforce CPU, memory and process bounds. |
| Component risk contribution | An asset's weight multiplied by its marginal volatility contribution. These contributions sum to portfolio volatility. |
| Compounding | Applying each return to the wealth reached after the previous returns. |
| Corporate action | A split, dividend, merger or similar event that changes how prices and holdings should be accounted for. |
| Covariance and correlation | Covariance measures joint variability in native units. Correlation scales it by each series' volatility to a unitless value between −1 and 1. |
| Drawdown and recovery | The loss relative to a running peak and the first subsequent session returning to that peak. |
| Drift | A change in holdings' portfolio weights caused by different price moves when no rebalancing occurs. |
| Drawdown floor | The reference in the metric begins at initial wealth, which catches an initial-period loss. |
| ETF look-through | Tracing each invested fund into disclosed underlying holdings and mapping securities to issuer exposure. |
| Factor | A chosen observable considered a proxy for a source of return variation, such as market or rate changes. |
| Frozen holdout | A later period kept outside model selection and scored only with an already recorded development configuration. |
| Gross and net | Performance under the execution simulation with zero costs, and performance with the configured costs. |
| HHI and effective holdings | Allocation HHI is the sum of squared weights. Its reciprocal gives the equal-weight count with the same HHI. |
| HMAC | A keyed message authentication code. It shows the signed request and result hash match a server-issued freeze. |
| Infeasible | No admissible solution satisfies the model's declared target and constraints. |
| Look-ahead bias | Using information that would have been unavailable at the date a simulated decision was made. |
| Mahalanobis magnitude | Distance scaled by a covariance matrix, taking account of factor size and correlations. |
| Marginal volatility contribution | A derivative giving the instantaneous change in volatility per small increase in a weight in the analytical formula. |
| Merge base and merge commit | The common ancestor used for a comparison, and a Git commit that preserves both lines of ancestry as parents. |
| Multicollinearity | Predictor columns move together enough that their fitted individual effects become hard to distinguish. |
| Ordinary least squares (OLS) | Fitting a linear relationship by minimizing the squared residuals of the observed returns. |
| P&L | Monetary profit and loss. A return is the corresponding proportion of initial wealth for a whole period. |
| Provenance and snapshot hash | Information about the data origin and processing and a digest that can identify exact input bytes or a canonical request. |
| Readiness and liveness | Whether a service can serve valid traffic, and whether the process is alive. |
| Rebalance | Restore the portfolio to target allocation weights before the next return. |
| Reverse stress | Start from a target loss and solve for shocks that can cause it under a chosen model. |
| Sharpe ratio | Mean excess return per unit of volatility. The project uses a zero risk-free rate and no finite value with zero variance. |
| Slippage | A modeled difference between the observed opening price and the execution price. |
| Survivorship bias | Selecting securities known now to still be listed or observable, which may exclude failed or delisted assets. |
| Turnover | A measure of portfolio trading activity. The simulator sums trade notional at the observed open divided by pre-trade open equity. |
| Unresolved allocation | Weight whose holdings or issuer cannot be established from the supplied data at the declared cutoff. |
| Walk-forward and warm-up | Fit on an earlier training window and evaluate on subsequent data. Warm-up history initializes the indicators before performance scoring. |
