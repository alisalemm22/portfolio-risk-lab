"""FastAPI composition root for the local portfolio research backend."""

from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from . import market, strategies
from .advanced_demos import advanced_demos
from .analysis import APP_VERSION, PREFIX, _runtime, analysis_routes
from .errors import StrictJsonBoundary, error_response, install_error_handlers
from .operational import AnalysisExecutor, OperationalBoundary
from .schemas import AnalysisResponse, ErrorResponse
from .settings import ApiSettings


FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
ANALYSIS_ERRORS = {
    400: {"model": ErrorResponse, "description": "Malformed or ambiguous JSON"},
    413: {"model": ErrorResponse, "description": "Request is too large"},
    415: {"model": ErrorResponse, "description": "Unsupported request media or encoding"},
    422: {"model": ErrorResponse, "description": "Invalid schema or financial input"},
    408: {"model": ErrorResponse, "description": "Request upload exceeded its time limit"},
    429: {"model": ErrorResponse, "description": "Analysis rate limit reached"},
    500: {"model": ErrorResponse, "description": "Analysis could not be completed"},
    503: {"model": ErrorResponse, "description": "Analysis capacity or worker unavailable"},
    504: {"model": ErrorResponse, "description": "Analysis exceeded its execution deadline"},
}


def _register_analysis(app, executor, path, schema, examples, summary):
    # The runtime annotation supplies FastAPI with each route's strict request model.
    example_data = {key: {"summary": key, "value": value} for key, value in examples.items()}

    async def endpoint(request: Request, body: schema = Body(..., openapi_examples=example_data)):
        return await executor.run(request, path, body)

    app.add_api_route(
        PREFIX + path, endpoint, methods=["POST"], response_model=AnalysisResponse,
        responses=ANALYSIS_ERRORS,
        name=path.strip("/").replace("/", "_").replace("-", "_"), summary=summary,
    )


def create_app(settings=None, *, executor=None):
    settings = settings if settings is not None else ApiSettings.from_environment()
    executor = AnalysisExecutor(settings) if executor is None else executor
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

    routes = analysis_routes()
    datasets = {}
    demos = market.market_demos(FIXTURES) + strategies.strategy_demos(FIXTURES) + advanced_demos(FIXTURES)
    for dataset_id, path, payload in demos:
        schema, _, summary = routes[path]
        normalized = schema.model_validate(payload)
        datasets[dataset_id] = {
            "id": dataset_id, "endpoint": PREFIX + path, "description": summary,
            "classification": "synthetic", "request": normalized.model_dump(mode="json", exclude_none=True),
        }
    for path, (schema, _, summary) in routes.items():
        examples = {key: demo["request"] for key, demo in datasets.items() if demo["endpoint"] == PREFIX + path}
        _register_analysis(app, executor, path, schema, examples, summary)

    @app.get(PREFIX + "/health", tags=["Application"])
    async def health():
        return {"status": "ok", "application_version": APP_VERSION}

    @app.get(PREFIX + "/ready", tags=["Application"])
    async def readiness():
        return {"status": "ready", "application_version": APP_VERSION}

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
    async def run_dataset(request: Request, dataset_id: str, body: dict[str, Any] | None = Body(default=None)):
        if body is not None:
            return error_response(422, "invalid_request", "A bundled demo does not accept request overrides.")
        demo = dataset(dataset_id)
        path = demo["endpoint"][len(PREFIX):]
        schema, _, _ = routes[path]
        return await executor.run(request, path, schema.model_validate(demo["request"]), dataset_id=dataset_id)

    app.add_middleware(
        OperationalBoundary,
        settings=settings,
        endpoints={route.path: route.name for route in app.routes
                   if route.path.startswith(PREFIX + "/") and "{" not in route.path},
        version=APP_VERSION,
    )
    return app


app = create_app()
