"""Public error contracts and strict JSON validation at the transport boundary."""

import asyncio

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from ..research_inputs import decode_json
from .settings import MAX_JSON_DEPTH, MAX_REQUEST_BODY_TIMEOUT_SECONDS


def _validate_body(body):
    document = decode_json(body.decode("utf-8"))
    levels = [iter((document,))]
    while levels:
        try:
            value = next(levels[-1])
        except StopIteration:
            levels.pop()
            continue
        if isinstance(value, (list, dict)):
            if len(levels) > MAX_JSON_DEPTH:
                raise ValueError("JSON exceeds the nesting limit.")
            levels.append(iter(value.values() if isinstance(value, dict) else value))


def error_response(status, code, message, details=(), *, headers=None):
    return JSONResponse(
        {"error": {"code": code, "message": message, "details": list(details)}},
        status_code=status, headers=headers,
    )


def install_error_handlers(app):
    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        details = [
            {"field": ".".join(str(part)[:80] for part in issue["loc"])[:240], "type": issue["type"]}
            for issue in error.errors()[:16]
        ]
        return error_response(422, "invalid_request", "Request does not match the endpoint schema.", details)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException):
        messages = {404: ("not_found", "The requested resource does not exist."),
                    405: ("method_not_allowed", "This method is not available for the resource.")}
        code, message = messages.get(error.status_code, ("request_failed", "The request could not be completed."))
        return error_response(error.status_code, code, message, headers=error.headers)

    @app.exception_handler(Exception)
    async def internal_error(_request: Request, _error: Exception):
        return error_response(500, "internal_error", "Unable to complete the analysis.")


class StrictJsonBoundary:
    """Reject oversized or ambiguous JSON before FastAPI parses input."""

    def __init__(self, app, max_body_bytes):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/") or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        content_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
        encoding = headers.get(b"content-encoding", b"identity").strip().lower()
        if encoding != b"identity":
            await error_response(415, "unsupported_encoding", "Send uncompressed JSON.")(scope, receive, send)
            return
        if b"content-length" in headers:
            length = headers[b"content-length"]
            if not length.isdigit() or len(length) > 19:
                await error_response(400, "invalid_content_length", "Invalid Content-Length.")(scope, receive, send)
                return
            if int(length) > self.max_body_bytes:
                await error_response(413, "request_too_large", "Request exceeds the body limit.")(scope, receive, send)
                return

        body = bytearray()
        try:
            async with asyncio.timeout(MAX_REQUEST_BODY_TIMEOUT_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > self.max_body_bytes:
                        await error_response(413, "request_too_large", "Request exceeds the body limit.")(scope, receive, send)
                        return
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            scope.setdefault("state", {})["operation_event"] = "request_timeout"
            await error_response(408, "request_timeout", "Request upload exceeded its time limit.")(scope, receive, send)
            return
        if body:
            if not (content_type == b"application/json"
                    or content_type.startswith(b"application/") and content_type.endswith(b"+json")):
                await error_response(415, "unsupported_media_type", "Send a JSON request.")(scope, receive, send)
                return
            try:
                _validate_body(body)
            except (ValueError, RecursionError):
                await error_response(
                    400, "invalid_json", "Use valid UTF-8 JSON with unique fields and finite numbers.",
                )(scope, receive, send)
                return

        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)
