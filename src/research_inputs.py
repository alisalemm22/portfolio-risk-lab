"""Shared readers and validation for offline research inputs."""

import csv
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re

import pandas as pd

from .strategy import validate_sessions


def _unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"Duplicate JSON field: {key}.")
        fields[key] = value
    return fields


def _reject_nonfinite(value):
    raise ValueError(f"Non-finite JSON number: {value}.")


def _finite_float(value):
    decoded = float(value)
    if not math.isfinite(decoded):
        _reject_nonfinite(value)
    return decoded


def decode_json(content):
    """Parse a JSON document with unique keys and finite numbers."""
    return json.loads(
        content, object_pairs_hook=_unique_fields, parse_constant=_reject_nonfinite,
        parse_float=_finite_float,
    )


def read_config(config_path):
    """Load a strict JSON experiment configuration."""
    return decode_json(Path(config_path).read_text(encoding="utf-8"))


def read_session_calendar(path):
    """Read a nonempty Date-only CSV of expected, ordered trading sessions."""
    with Path(path).open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    if len(rows) < 2 or rows[0] != ["Date"]:
        raise ValueError("Session calendar must have a Date header and at least one session.")
    sessions = rows[1:]
    if any(len(row) != 1 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row[0]) for row in sessions):
        raise ValueError("Each session calendar row must contain exactly one YYYY-MM-DD date.")
    calendar = pd.DatetimeIndex([date.fromisoformat(row[0]) for row in sessions])
    validate_sessions(calendar)
    return calendar


def configured_session_calendar(config, config_path):
    """Load a calendar relative to its experiment configuration, if provided."""
    calendar_path = config.get("session_calendar")
    if calendar_path is None:
        return None
    if not isinstance(calendar_path, str) or not calendar_path.strip():
        raise ValueError("Session calendar must be a path to a Date-only CSV or null.")
    return read_session_calendar(Path(config_path).parent / calendar_path)


def validate_session_coverage(observed, expected, *, start=None, end=None):
    """Check exact session dates in an inclusive, explicitly bounded scope."""
    validate_sessions(observed)
    if observed.empty and (start is None or end is None):
        raise ValueError("Session coverage needs observed dates or explicit start and end bounds.")
    start = observed[0] if start is None else pd.Timestamp(start)
    end = observed[-1] if end is None else pd.Timestamp(end)
    for boundary in (start, end):
        validate_sessions(pd.DatetimeIndex([boundary]))
    if start > end:
        raise ValueError("Session coverage start must be on or before its end.")
    observed = observed[(observed >= start) & (observed <= end)]
    metadata = {
        "status": "unverified",
        "start": start.date().isoformat(),
        "end": end.date().isoformat(),
        "observed_sessions": len(observed),
        "expected_sessions": None,
        "expected_sessions_sha256": None,
    }
    if expected is None:
        return metadata
    validate_sessions(expected)
    complete_bounds = not expected.empty and expected[0] <= start and end <= expected[-1]
    expected = expected[(expected >= start) & (expected <= end)]
    mismatches = []
    if not complete_bounds:
        mismatches.append("Session calendar does not cover the requested start and end dates.")
    for label, dates in (
        ("Missing sessions", expected.difference(observed)),
        ("Unexpected sessions", observed.difference(expected)),
    ):
        if len(dates):
            listed = ", ".join(day.date().isoformat() for day in dates[:10])
            remainder = f" and {len(dates) - 10} more" if len(dates) > 10 else ""
            mismatches.append(f"{label}: {listed}{remainder}.")
    if mismatches:
        raise ValueError(" ".join(mismatches))
    canonical = "".join(f"{day.date().isoformat()}\n" for day in expected)
    return metadata | {
        "status": "validated",
        "expected_sessions": len(expected),
        "expected_sessions_sha256": hashlib.sha256(canonical.encode("ascii")).hexdigest(),
    }
