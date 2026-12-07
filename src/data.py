import numpy as np
import yfinance as yf

def load_data(tickers, start, end):
    download = yf.download(tickers, start=start, end=end)
    if download.empty or "Close" not in download:
        raise ValueError("The data provider returned no closing prices.")
    data = download["Close"]
    missing = [ticker for ticker in tickers if ticker not in data or data[ticker].isna().all()]
    if missing:
        raise ValueError(f"Missing closing prices for tickers: {', '.join(missing)}")
    return data

def get_daily_returns(data):
    if len(data) < 2:
        raise ValueError("At least two closing prices are required to calculate daily returns.")
    prices = data.astype(float)
    values = prices.to_numpy()
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Closing prices must be finite, positive, and contain no missing values.")
    return prices.pct_change(fill_method=None).iloc[1:]
