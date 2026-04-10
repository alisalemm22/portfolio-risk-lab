import numpy as np

def calculate_portfolio_returns(daily_returns, weights):
    return daily_returns.dot(weights)

def calculate_metrics(portfolio_returns):
    volatility = portfolio_returns.std() * np.sqrt(252)
    sharpe = (portfolio_returns.mean() * 252) / volatility
    rolling_max = (1 + portfolio_returns).cumprod().cummax()
    drawdown = ((1 + portfolio_returns).cumprod() - rolling_max) / rolling_max
    max_drawdown = drawdown.min()
    return volatility, sharpe, max_drawdown

def calculate_cumulative(returns):
    return (1 + returns).cumprod() - 1
