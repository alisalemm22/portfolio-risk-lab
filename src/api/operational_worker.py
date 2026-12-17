"""Private single-analysis worker. Its only output is a bounded response frame."""

import sys

from starlette.responses import JSONResponse

from ..research_inputs import decode_json
from .analysis import _analyze, analysis_routes
from .errors import error_response
from .operational import MAX_WORKER_RESPONSE_BYTES


def main():
    try:
        request = decode_json(sys.stdin.buffer.read())
        key = bytes.fromhex(request["signing_key"]) if "signing_key" in request else None
        schema, handler, _ = analysis_routes(key)[request["path"]]
        body = schema.model_validate(request["body"])
        result = _analyze(handler, body, dataset_id=request["dataset_id"])
        response = result if isinstance(result, JSONResponse) else JSONResponse(result.model_dump(mode="json"))
        if len(response.body) + 4 > MAX_WORKER_RESPONSE_BYTES:
            return 1
    except Exception:
        # Deliberately omit all exception details: they can contain a request, price, key or token.
        response = error_response(500, "internal_error", "Unable to complete the analysis.")
    sys.stdout.buffer.write(f"{response.status_code}\n".encode("ascii") + response.body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
