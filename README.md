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
