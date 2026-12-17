"""Construct API requests from bundled factor, reverse stress, and ETF fixtures."""

import math
from pathlib import Path

from ..etf_research import read_holdings_snapshot
from ..research import read_snapshot
from ..research_inputs import read_config, read_session_calendar


def _snapshot_table(path: Path) -> dict:
    table = read_snapshot(path.read_bytes())
    columns = {}
    for label, series in table.items():
        values = [None if not value.strip() else float(value) for value in series]
        if any(value is not None and not math.isfinite(value) for value in values):
            raise ValueError(f"Demo snapshot {path.name} contains a non-finite value in {label}.")
        columns[label] = values
    return {
        "dates": [session.date().isoformat() for session in table.index],
        "columns": columns,
    }


def _factor_request(fixtures: Path, config_name: str, extra_fields: tuple[str, ...]) -> dict:
    config = read_config(fixtures / config_name)
    fields = (
        "weights", "factor_units", "as_of", "estimation_window", "sensitivity_windows",
        "currency", "initial_capital", *extra_fields,
    )
    request = {key: config[key] for key in fields if key in config}
    request["asset_returns"] = _snapshot_table(fixtures / config["asset_snapshot"])
    request["factor_observations"] = _snapshot_table(fixtures / config["factor_snapshot"])
    if config.get("session_calendar") is not None:
        dates = read_session_calendar(fixtures / config["session_calendar"])
        request["session_calendar"] = [session.date().isoformat() for session in dates]
    return request


def advanced_demos(fixtures: Path) -> list[tuple[str, str, dict]]:
    """Return stable demo slugs, endpoint paths, and self-contained request bodies."""
    factors = _factor_request(fixtures, "factor_v1.json", ("scenarios",))
    reverse = _factor_request(
        fixtures, "reverse_stress_v1.json", ("target_losses", "factor_bounds", "bound_scenarios"),
    )

    config = read_config(fixtures / "etf_v1.json")
    exposure_fields = (
        "weights", "securities", "as_of", "currency", "max_depth", "max_age_days",
        "allow_unknown_publication",
    )
    exposure = {key: config[key] for key in exposure_fields if key in config}
    holdings = read_holdings_snapshot((fixtures / config["holdings_snapshot"]).read_bytes())
    exposure["holdings"] = [
        {field: None if value == "" else value for field, value in holding.items()}
        for holding in holdings
    ]
    return [
        ("factor-shocks", "/stress/factors", factors),
        ("reverse-stress", "/stress/reverse", reverse),
        ("etf-exposure", "/etf/exposure", exposure),
        ("etf-shocks", "/etf/shocks", {**exposure, "scenarios": config["scenarios"]}),
    ]
