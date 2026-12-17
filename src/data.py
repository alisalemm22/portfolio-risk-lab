import numpy as np
import pandas as pd
import yfinance as yf

from .strategy import validate_sessions

PRICE_ADJUSTMENT_POLICY = "split_and_dividend_adjusted_close"


def load_data(tickers, start, end):
    """Return adjusted closes as a date-by-ticker DataFrame."""
    tickers = [tickers] if isinstance(tickers, str) else list(tickers)
    if not tickers or any(not isinstance(t, str) or not t.strip() for t in tickers):
        raise ValueError("Provide at least one nonempty ticker symbol.")
    if len(set(tickers)) != len(tickers):
        raise ValueError("Requested ticker symbols must be unique.")
    download = yf.download(
        tickers, start=start, end=end, interval="1d", auto_adjust=True,
        group_by="column", multi_level_index=True,
    )
    if download.empty or "Close" not in download:
        raise ValueError("The data provider returned no closing prices.")
    data = download["Close"]
    if isinstance(data, pd.Series):
        if len(tickers) != 1:
            raise ValueError("The data provider returned unlabeled closes for multiple tickers.")
        data = data.to_frame(tickers[0])
    if not data.columns.is_unique:
        raise ValueError("Closing price ticker columns must be unique.")
    missing = [ticker for ticker in tickers if ticker not in data or data[ticker].isna().all()]
    if missing:
        raise ValueError(f"Missing closing prices for tickers: {', '.join(missing)}")
    return data.loc[:, tickers]


def closing_prices_for_window(prices, start, end):
    """Select scored closes plus the immediately preceding close."""
    index = prices.index
    validate_sessions(index)
    if index.empty or start <= index[0] or end > index[-1]:
        raise ValueError("Snapshot must include a closing price before start and cover the end date.")
    first = index.searchsorted(start) - 1
    stop = index.searchsorted(end, side="right")
    return prices.iloc[first:stop]


def get_daily_returns(data):
    if not isinstance(data, (pd.Series, pd.DataFrame)):
        raise ValueError("Closing prices must be a pandas Series or DataFrame.")
    if isinstance(data, pd.DataFrame) and (not data.columns.is_unique or not len(data.columns)):
        raise ValueError("Closing prices must have at least one unique ticker column.")
    if data.index.hasnans or not data.index.is_unique or not data.index.is_monotonic_increasing:
        raise ValueError("Closing price timestamps must be present, unique, and sorted ascending.")
    if len(data) < 2:
        raise ValueError("At least two closing prices are required to calculate daily returns.")
    if np.iscomplexobj(data.to_numpy()):
        raise ValueError("Closing prices must be real numbers.")
    prices = data.astype(float)
    values = prices.to_numpy()
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("Closing prices must be finite, positive, and contain no missing values.")
    returns = prices.pct_change(fill_method=None).iloc[1:]
    if not np.isfinite(returns.to_numpy()).all():
        raise ValueError("Closing prices produced non-finite daily returns.")
    if (returns.to_numpy() <= -1).any():
        raise ValueError("Positive closing prices produced a -100% return at the supported numerical precision.")
    return returns
