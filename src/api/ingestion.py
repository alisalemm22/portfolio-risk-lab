"""Convert validated in-memory data to the research engines' input types."""

import hashlib
import json

import pandas as pd

from ..research_inputs import validate_session_coverage


def frame(table):
    return pd.DataFrame(table.columns, index=pd.DatetimeIndex(table.dates), dtype=float)


def session_coverage(index, calendar, *, start=None, end=None):
    expected = None if calendar is None else pd.DatetimeIndex(calendar)
    return validate_session_coverage(index, expected, start=start, end=end)


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()
