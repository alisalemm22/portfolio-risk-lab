import yfinance as yf

def load_data(tickers, start, end):
    data = yf.download(tickers, start=start, end=end)["Close"]
    return data

def get_daily_returns(data):
    return data.pct_change().dropna()
