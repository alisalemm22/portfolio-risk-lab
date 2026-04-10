def run_backtest(daily_returns, ticker):
    data = daily_returns[[ticker]].copy()
    data["SMA_20"] = data[ticker].rolling(20).mean()
    data["SMA_50"] = data[ticker].rolling(50).mean()
    data["Signal"] = (data["SMA_20"] > data["SMA_50"]).astype(int)
    data["Strategy Return"] = data[ticker] * data["Signal"].shift(1)
    data["Cumulative Market"] = (1 + data[ticker]).cumprod() - 1
    data["Cumulative Strategy"] = (1 + data["Strategy Return"]).cumprod() - 1
    return data
