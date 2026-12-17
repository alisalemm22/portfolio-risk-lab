"""A bounded client for the dashboard's trusted, versioned API origin."""

import os
import time

import httpx
from pydantic import ValidationError

from ..api.ingestion import canonical_bytes
from ..api.schemas import AnalysisResponse
from ..api.settings import MAX_BODY_BYTES
from ..research_inputs import decode_json


PREFIX = "/api/v1"
DEFAULT_API_URL = "http://127.0.0.1:8765"
MAX_RESPONSE_BYTES = 12 * 1024 * 1024
READ_TIMEOUT_SECONDS = 15
TOTAL_TIMEOUT_SECONDS = 20
DEMO_ENDPOINTS = {
    "portfolio": "/portfolio",
    "portfolio-lab": "/portfolio",
    "strategy-v1": "/strategy/backtest",
    "reliability-v1": "/strategy/walk-forward/development",
    "attribution": "/risk/attribution",
    "historical-stress": "/stress/historical",
    "factor-shocks": "/stress/factors",
    "reverse-stress": "/stress/reverse",
    "etf-exposure": "/etf/exposure",
    "etf-shocks": "/etf/shocks",
}
ANALYSIS_PATHS = frozenset((*DEMO_ENDPOINTS.values(), "/strategy/walk-forward/holdout"))

_STATUS_MESSAGES = {
    400: "The backend rejected malformed data.",
    401: "The backend could not authorize the request.",
    403: "The backend refused the request.",
    404: "This analysis or dataset is unavailable on the backend.",
    413: "The request exceeds the backend size limit.",
    415: "The request format is unsupported.",
    422: "Inputs did not pass backend financial or coverage validation.",
    429: "The backend is busy. Try again shortly.",
}


class ApiError(RuntimeError):
    """An API error with a safe, dashboard-ready message."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def _trusted_origin(value):
    try:
        url = httpx.URL(value)
    except (TypeError, ValueError, httpx.InvalidURL) as error:
        raise ApiError("The dashboard API origin configuration is invalid.") from error
    if (url.scheme not in ("http", "https") or not url.host or url.userinfo
            or url.path != "/" or url.query or url.fragment):
        raise ApiError("The dashboard API origin must be an HTTP(S) origin.")
    return str(url).rstrip("/")


class ApiClient:
    """Send requests only to static endpoints on a server-configured origin."""

    def __init__(self, *, base_url=None, transport=None):
        origin = os.environ.get("PORTFOLIO_DASHBOARD_API_URL", DEFAULT_API_URL) if base_url is None else base_url
        self._origin = _trusted_origin(origin)
        self._transport = transport

    def _request(self, method, path, payload=None):
        data = None
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if payload is not None:
            try:
                data = canonical_bytes(payload)
            except (ValueError, TypeError, RecursionError) as error:
                raise ApiError("The request must contain finite JSON data.") from error
            if len(data) > MAX_BODY_BYTES:
                raise ApiError("The request exceeds the allowed size.")
            headers["Content-Type"] = "application/json"
        deadline = time.monotonic() + TOTAL_TIMEOUT_SECONDS
        options = {
            "trust_env": False, "follow_redirects": False,
            "timeout": httpx.Timeout(READ_TIMEOUT_SECONDS, connect=2.0, write=5.0, pool=2.0),
            "transport": self._transport,
        }
        try:
            with httpx.Client(**options) as client:
                with client.stream(method, self._origin + PREFIX + path, content=data, headers=headers) as response:
                    if not response.is_success:
                        message = _STATUS_MESSAGES.get(response.status_code, "The backend could not complete the request.")
                        raise ApiError(message, status_code=response.status_code)
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    encoding = response.headers.get("content-encoding", "identity").strip().lower()
                    if content_type != "application/json" or encoding != "identity":
                        raise ApiError("The backend returned an unsupported response format.")
                    length = response.headers.get("content-length", "")
                    if length and (not length.isascii() or not length.isdecimal()
                                   or len(length) > 19 or int(length) > MAX_RESPONSE_BYTES):
                        raise ApiError("The backend response exceeds the allowed size.")
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if time.monotonic() > deadline:
                            raise ApiError("The backend response exceeded the time limit.")
                        if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise ApiError("The backend response exceeds the allowed size.")
                        raw.extend(chunk)
                    if time.monotonic() > deadline:
                        raise ApiError("The backend response exceeded the time limit.")
        except httpx.TimeoutException as error:
            raise ApiError("The backend response exceeded the time limit.") from error
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise ApiError("The dashboard could not reach the portfolio backend.") from error
        try:
            result = decode_json(bytes(raw))
        except (ValueError, RecursionError) as error:
            raise ApiError("The backend did not return valid JSON.") from error
        if not isinstance(result, dict):
            raise ApiError("The backend returned an unexpected response.")
        return result

    def health(self):
        result = self._request("GET", "/health")
        if result.get("status") != "ok" or not isinstance(result.get("application_version"), str):
            raise ApiError("The backend did not report a healthy application.")
        return result

    def version(self):
        result = self._request("GET", "/version")
        if result.get("api_version") != "v1" or not isinstance(result.get("application_version"), str):
            raise ApiError("The backend API version is incompatible with this dashboard.")
        return result

    def dataset(self, slug):
        self._check_slug(slug)
        result = self._request("GET", f"/datasets/{slug}")
        if (result.get("id") != slug or result.get("endpoint") != PREFIX + DEMO_ENDPOINTS[slug]
                or result.get("classification") != "synthetic" or not isinstance(result.get("request"), dict)):
            raise ApiError("The backend returned unexpected demonstration metadata.")
        return result

    def demo(self, slug):
        self._check_slug(slug)
        return self._analysis(self._request("POST", f"/datasets/{slug}/run"))

    def analyze(self, path, body):
        if not isinstance(path, str) or path not in ANALYSIS_PATHS:
            raise ApiError("This analysis endpoint is unavailable.")
        if not isinstance(body, dict):
            raise ApiError("The analysis request must be an object.")
        return self._analysis(self._request("POST", path, body))

    @staticmethod
    def _check_slug(slug):
        if not isinstance(slug, str) or slug not in DEMO_ENDPOINTS:
            raise ApiError("This demonstration dataset is unavailable.")

    @staticmethod
    def _analysis(result):
        try:
            AnalysisResponse.model_validate(result)
        except ValidationError as error:
            raise ApiError("The backend returned an unexpected analysis report.") from error
        return result
