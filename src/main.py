import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import matplotlib.pyplot as plt
from data import load_data, get_daily_returns
from portfolio import calculate_portfolio_returns, calculate_metrics, calculate_cumulative

# --- Settings ---
WEIGHTS = {"AAPL": 0.3, "MSFT": 0.2, "SPY": 0.3, "JPM": 0.2}
TICKERS = list(WEIGHTS)
START = "2024-01-01"
END = "2025-01-01"

# --- Load Data ---
data = load_data(TICKERS, START, END)
daily_returns = get_daily_returns(data)

# --- Portfolio ---
portfolio_returns = calculate_portfolio_returns(daily_returns, WEIGHTS)
volatility, sharpe, max_drawdown = calculate_metrics(portfolio_returns)
portfolio_cumulative = calculate_cumulative(portfolio_returns)
spy_cumulative = calculate_cumulative(daily_returns["SPY"])

print("=== Portfolio Risk Metrics ===")
print(f"Annual Volatility:  {volatility:.2%}")
sharpe_display = f"{sharpe:.2f}" if sharpe is not None else "Undefined (zero volatility)"
print(f"Sharpe Ratio:       {sharpe_display}")
print(f"Max Drawdown:       {max_drawdown:.2%}")

# --- Plot Portfolio ---
plt.figure(figsize=(12, 6))
plt.plot(portfolio_cumulative.index, portfolio_cumulative, label="Portfolio")
plt.plot(spy_cumulative.index, spy_cumulative, label="SPY Benchmark", linestyle="--")
plt.title("Portfolio vs SPY 2024")
plt.legend()
plt.grid(True)
plt.show()
