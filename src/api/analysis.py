"""Shared analysis routing and response assembly for the API and its isolated worker."""

from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from importlib.metadata import version
import math
import platform

import numpy as np
import pandas as pd

from ..research import code_version
from . import advanced, market, strategies
from .errors import error_response
from .ingestion import digest
from .schemas import AnalysisResponse


APP_VERSION = "1.0.0"
PREFIX = "/api/v1"
DATA_FIELDS = {
    "prices", "returns", "daily_returns", "asset_returns", "factor_observations", "holdings",
    "session_calendar", "holdout_prices", "securities",
}
SOURCE_FILES = ("api/advanced_demos.py", "api/analysis.py", "api/app.py", "api/errors.py", "api/ingestion.py",
                "api/operational.py", "api/operational_worker.py", "api/schemas.py", "api/settings.py",
                "research.py", "research_inputs.py")


@lru_cache
def _runtime(sources):
    return {
        "code": code_version(tuple(sorted(set(SOURCE_FILES + sources)))),
        "dependencies": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("fastapi", "pydantic", "numpy", "pandas", "scipy", "uvicorn")},
        },
    }


def _split_settings(record, hashes, prefix=""):
    settings = {}
    for name, value in record.items():
        location = f"{prefix}{name}"
        if name in DATA_FIELDS and value is not None:
            hashes[location] = digest(value)
        elif name == "freeze_token":
            continue
        elif name == "development" and isinstance(value, dict):
            settings[name] = _split_settings(value, hashes, f"{location}.")
        else:
            settings[name] = value
    return settings


def _json_value(value, nonfinite):
    if value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, np.generic):
        return _json_value(value.item(), nonfinite)
    if isinstance(value, float) and not math.isfinite(value):
        nonfinite.append(True)
        return None
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {key: _json_value(item, nonfinite) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item, nonfinite) for item in value]
    return value


def _response(body, analysis, *, dataset_id=None):
    request = body.model_dump(mode="json")
    snapshot_hashes = {}
    settings = _split_settings(request, snapshot_hashes)
    declaration = getattr(body, "provenance", None)
    provenance = {
        "classification": "synthetic" if dataset_id else "user_provided",
        "verification": "bundled_fixture" if dataset_id else "unverified",
        "dataset_id": dataset_id,
        "declared": declaration.model_dump(mode="json") if declaration else None,
    }
    nonfinite = []
    results = _json_value(analysis.results, nonfinite)
    return AnalysisResponse(
        results=results,
        assumptions={"currency": body.currency, **analysis.assumptions},
        coverage=analysis.coverage,
        warnings=[*analysis.warnings] + (
            ["A non-finite result was represented as null."] if nonfinite else []
        ),
        experiment=settings,
        reproducibility={
            "request_sha256": digest(request),
            "snapshot_sha256": snapshot_hashes,
            "data_provenance": provenance,
            **_runtime(tuple(analysis.sources)),
        },
        application_version=APP_VERSION,
    )


def _analyze(handler, body, *, dataset_id=None):
    try:
        result = handler(body)
    except strategies.InvalidHoldoutFreeze:
        return error_response(422, "invalid_holdout_freeze",
                              "The freeze is invalid for this development run. Run development again to freeze a holdout.")
    except (ValueError, TypeError, ArithmeticError):
        return error_response(422, "invalid_financial_input",
                              "Inputs do not satisfy the financial model or data coverage requirements.")
    return _response(body, result, dataset_id=dataset_id)


def analysis_routes(signing_key=None):
    return {
        "/portfolio": (market.PortfolioRequest, market.portfolio, "Portfolio performance and risk"),
        "/strategy/backtest": (strategies.BacktestRequest, strategies.backtest, "Moving-average backtest"),
        "/strategy/walk-forward/development": (
            strategies.DevelopmentRequest,
            lambda body: strategies.development(body, signing_key),
            "Walk-forward development and signed freeze",
        ),
        "/strategy/walk-forward/holdout": (
            strategies.HoldoutRequest,
            lambda body: strategies.holdout(body, signing_key),
            "Score a separate holdout against its verified freeze",
        ),
        "/risk/attribution": (market.AttributionRequest, market.attribution, "Volatility attribution"),
        "/stress/historical": (market.HistoricalStressRequest, market.historical_stress, "Historical replay"),
        "/stress/factors": (advanced.FactorRequest, advanced.factors, "Factor estimation and forward shocks"),
        "/stress/reverse": (advanced.ReverseRequest, advanced.reverse, "Constrained reverse stress"),
        "/etf/exposure": (advanced.ETFExposureRequest, advanced.etf_exposure, "ETF issuer exposure and overlap"),
        "/etf/shocks": (advanced.ETFShockRequest, advanced.etf_shocks, "Issuer and sector exposure shocks"),
    }
