"""Shared readers and validation for offline research inputs."""

import json
import math
from pathlib import Path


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
