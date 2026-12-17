"""Trading targets computed from prices known at each close."""

from numbers import Integral

import numpy as np
import pandas as pd

DEFAULT_SHORT_WINDOW = 20
DEFAULT_LONG_WINDOW = 50


def validate_sessions(index):
    if (
        not isinstance(index, pd.DatetimeIndex)
        or index.tz is not None
        or index.hasnans
        or not index.is_unique
        or not index.is_monotonic_increasing
        or not index.equals(index.normalize())
    ):
        raise ValueError("Session dates must be timezone-naive, unique, and sorted ascending.")


def validate_prices(prices, *, label, allow_missing=False):
    numeric = pd.to_numeric(prices, errors="raise")
    if np.iscomplexobj(numeric.to_numpy()) or pd.api.types.is_bool_dtype(numeric):
        raise ValueError(f"{label} prices must be real numbers.")
    numeric = numeric.astype(float)
    available = numeric.dropna() if allow_missing else numeric
    if not np.isfinite(available).all() or (available <= 0).any():
        raise ValueError(f"{label} prices must be finite and positive when required.")
    return numeric


def moving_average_signals(
    close, *, short_window=DEFAULT_SHORT_WINDOW, long_window=DEFAULT_LONG_WINDOW,
):
    """Return close-based targets. A target is missing during warm-up."""
    if not all(isinstance(window, Integral) and not isinstance(window, bool)
               for window in (short_window, long_window)):
        raise ValueError("Moving-average windows must be integers.")
    if not 0 < short_window < long_window:
        raise ValueError("Windows must satisfy 0 < short_window < long_window.")
    validate_sessions(close.index)
    close = validate_prices(close, label="Close")
    short_sma = close.rolling(short_window).mean()
    long_sma = close.rolling(long_window).mean()
    target = (short_sma > long_sma).astype("Int64").where(long_sma.notna())
    return pd.DataFrame({"short_sma": short_sma, "long_sma": long_sma, "target": target})
