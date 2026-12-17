"""FastAPI composition root for the local portfolio research backend."""

from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from importlib.metadata import version
import math
from pathlib import Path
import platform
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import numpy as np
import pandas as pd

from ..research import code_version
from . import advanced, market, strategies
from .advanced_demos import advanced_demos
from .errors import StrictJsonBoundary, error_response, install_error_handlers
from .ingestion import digest
from .schemas import AnalysisResponse, ErrorResponse
from .settings import ApiSettings


APP_VERSION = "0.5.0"
PREFIX = "/api/v1"
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
DATA_FIELDS = {
    "prices", "returns", "daily_returns", "asset_returns", "factor_observations", "holdings",
    "session_calendar", "holdout_prices", "securities",
}
SOURCE_FILES = ("api/advanced_demos.py", "api/app.py", "api/errors.py", "api/ingestion.py",
                "api/schemas.py", "api/settings.py",
                "research.py", "research_inputs.py")
ANALYSIS_ERRORS = {
    400: {"model": ErrorResponse, "description": "Malformed or ambiguous JSON"},
    413: {"model": ErrorResponse, "description": "Request is too large"},
    415: {"model": ErrorResponse, "description": "Unsupported request media or encoding"},
    422: {"model": ErrorResponse, "description": "Invalid schema or financial input"},
    500: {"model": ErrorResponse, "description": "Analysis could not be completed"},
}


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
    except (ValueError, TypeError, ArithmeticError):
        return error_response(422, "invalid_financial_input",
                              "Inputs do not satisfy the financial model or data coverage requirements.")
    return _response(body, result, dataset_id=dataset_id)


def _register_analysis(app, path, schema, handler, examples, summary):
    # The runtime annotation supplies FastAPI with each route's strict request model.
    example_data = {key: {"summary": key, "value": value} for key, value in examples.items()}

    def endpoint(body: schema = Body(..., openapi_examples=example_data)):
        return _analyze(handler, body)

    app.add_api_route(
        PREFIX + path, endpoint, methods=["POST"], response_model=AnalysisResponse,
        responses=ANALYSIS_ERRORS,
        name=path.strip("/").replace("/", "_").replace("-", "_"), summary=summary,
    )


def create_app(settings=None):
    settings = settings if settings is not None else ApiSettings.from_environment()
    app = FastAPI(
        title="Portfolio Risk & Resilience Lab", version=APP_VERSION, debug=False,
        description="Versioned research calculations with in-memory data and reproducible metadata.",
    )
    install_error_handlers(app)
    app.add_middleware(StrictJsonBoundary, max_body_bytes=settings.max_body_bytes)
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST"], allow_headers=["Content-Type"], allow_credentials=False,
    )

    routes = {
        "/portfolio": (market.PortfolioRequest, market.portfolio, "Portfolio performance and risk"),
        "/strategy/backtest": (strategies.BacktestRequest, strategies.backtest, "Moving-average backtest"),
        "/strategy/walk-forward/development": (
            strategies.DevelopmentRequest,
            lambda body: strategies.development(body, settings.holdout_signing_key),
            "Walk-forward development and signed freeze",
        ),
        "/strategy/walk-forward/holdout": (
            strategies.HoldoutRequest,
            lambda body: strategies.holdout(body, settings.holdout_signing_key),
            "Score a separate holdout against its verified freeze",
        ),
        "/risk/attribution": (market.AttributionRequest, market.attribution, "Volatility attribution"),
        "/stress/historical": (market.HistoricalStressRequest, market.historical_stress, "Historical replay"),
        "/stress/factors": (advanced.FactorRequest, advanced.factors, "Factor estimation and forward shocks"),
        "/stress/reverse": (advanced.ReverseRequest, advanced.reverse, "Constrained reverse stress"),
        "/etf/exposure": (advanced.ETFExposureRequest, advanced.etf_exposure, "ETF issuer exposure and overlap"),
        "/etf/shocks": (advanced.ETFShockRequest, advanced.etf_shocks, "Issuer and sector exposure shocks"),
    }
    datasets = {}
    demos = market.market_demos(FIXTURES) + strategies.strategy_demos(FIXTURES) + advanced_demos(FIXTURES)
    for dataset_id, path, payload in demos:
        schema, _, summary = routes[path]
        normalized = schema.model_validate(payload)
        datasets[dataset_id] = {
            "id": dataset_id, "endpoint": PREFIX + path, "description": summary,
            "classification": "synthetic", "request": normalized.model_dump(mode="json", exclude_none=True),
        }
    for path, (schema, handler, summary) in routes.items():
        examples = {key: demo["request"] for key, demo in datasets.items() if demo["endpoint"] == PREFIX + path}
        _register_analysis(app, path, schema, handler, examples, summary)

    @app.get(PREFIX + "/health", tags=["Application"])
    def health():
        return {"status": "ok", "application_version": APP_VERSION}

    @app.get(PREFIX + "/version", tags=["Application"])
    def application_version():
        return {"api_version": "v1", "application_version": APP_VERSION, **_runtime(())}

    def dataset(dataset_id):
        if dataset_id not in datasets:
            raise HTTPException(404)
        return datasets[dataset_id]

    @app.get(PREFIX + "/datasets", tags=["Demonstrations"])
    def list_datasets():
        return {"datasets": [{k: v for k, v in demo.items() if k != "request"} for demo in datasets.values()]}

    @app.get(PREFIX + "/datasets/{dataset_id}", tags=["Demonstrations"],
             responses={404: {"model": ErrorResponse}})
    def read_dataset(dataset_id: str):
        return dataset(dataset_id)

    @app.post(PREFIX + "/datasets/{dataset_id}/run", tags=["Demonstrations"], response_model=AnalysisResponse,
              responses={**ANALYSIS_ERRORS, 404: {"model": ErrorResponse}})
    def run_dataset(dataset_id: str, body: dict[str, Any] | None = Body(default=None)):
        if body is not None:
            return error_response(422, "invalid_request", "A bundled demo does not accept request overrides.")
        demo = dataset(dataset_id)
        schema, handler, _ = routes[demo["endpoint"][len(PREFIX):]]
        return _analyze(handler, schema.model_validate(demo["request"]), dataset_id=dataset_id)

    return app


app = create_app()
