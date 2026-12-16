"""Bound API ingress and run each admitted analysis in a disposable, reaped process."""

import asyncio
from collections import Counter, deque
import json
import logging
import os
import signal
import sys
from threading import Lock
import time
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.responses import Response

from ..research_inputs import decode_json
from .errors import error_response


LOGGER = logging.getLogger("uvicorn.error.portfolio.operations")
RATE_WINDOW_SECONDS = 60
MAX_WORKER_RESPONSE_BYTES = 12 * 1024 * 1024
WORKER_COMMAND = (sys.executable, "-m", "src.api.operational_worker")
_SIGNED_PATHS = ("/strategy/walk-forward/development", "/strategy/walk-forward/holdout")
_WORKER_ENVIRONMENT = {
    "LANG", "LC_ALL", "LC_CTYPE", "MPLBACKEND", "MPLCONFIGDIR", "PATH",
    "PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "TZ", "WINDIR",
}
_THREAD_LIMITS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")


class OperationalBoundary:
    """Allow at most a fixed number of in-flight POSTs and bound rolling rate state."""

    def __init__(self, app, *, settings, endpoints, version):
        self.app = app
        self.endpoints = endpoints
        self.version = version
        self.concurrency = settings.analysis_concurrency
        self.rate = settings.analysis_rate_per_minute
        self.global_rate = 4 * self.rate
        self.active = 0
        self.recent = deque()
        self.peers = Counter()
        self.lock = Lock()

    def _admit(self, peer):
        now = time.monotonic()
        with self.lock:
            while self.recent and self.recent[0][0] <= now - RATE_WINDOW_SECONDS:
                _, expired_peer = self.recent.popleft()
                self.peers[expired_peer] -= 1
                if not self.peers[expired_peer]:
                    del self.peers[expired_peer]
            if self.peers[peer] >= self.rate or len(self.recent) >= self.global_rate:
                return 429
            self.recent.append((now, peer))
            self.peers[peer] += 1
            if self.active >= self.concurrency:
                return 503
            self.active += 1
        return None

    def _endpoint(self, path):
        if path in self.endpoints:
            return self.endpoints[path]
        parts = path.split("/")
        if parts[:4] == ["", "api", "v1", "datasets"]:
            if len(parts) == 5:
                return "read_dataset"
            if len(parts) == 6 and parts[-1] == "run":
                return "run_dataset"
        return "unmatched"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        started_at = time.monotonic()
        state = scope.setdefault("state", {})
        endpoint = self._endpoint(scope["path"])
        status = 0
        acquired = False

        async def respond(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        try:
            if scope["method"] == "POST" and scope["path"].startswith("/api/v1/"):
                # ASGI peer is the socket peer when Uvicorn runs with --no-proxy-headers.
                peer = (scope.get("client") or ("unknown",))[0]
                rejection = self._admit(peer)
                if rejection == 429:
                    state["operation_event"] = "analysis_rate_limited"
                    response = error_response(429, "analysis_rate_limited", "Analysis rate limit reached.",
                                              headers={"Retry-After": str(RATE_WINDOW_SECONDS)})
                    await response(scope, receive, respond)
                    return
                if rejection == 503:
                    state["operation_event"] = "analysis_overloaded"
                    response = error_response(503, "analysis_overloaded", "Analysis capacity is occupied.",
                                              headers={"Retry-After": "1"})
                    await response(scope, receive, respond)
                    return
                acquired = True
            await self.app(scope, receive, respond)
        except Exception:
            # Passing request exceptions on to the server can disclose payload or query data in tracebacks.
            state["operation_event"] = "internal_error"
            if not status:
                response = error_response(500, "internal_error", "Unable to complete the analysis.")
                await response(scope, receive, respond)
        finally:
            if acquired:
                with self.lock:
                    self.active -= 1
            event = state.get("operation_event", "request" if status else "client_disconnected")
            LOGGER.log(
                logging.WARNING if status >= 500 or event != "request" else logging.INFO,
                "event=%s request_id=%s endpoint=%s status=%d duration_ms=%.1f version=%s",
                event, request_id, endpoint, status, (time.monotonic() - started_at) * 1_000, self.version,
            )


class WorkerFailure(Exception):
    """The worker terminated or returned a response outside its contract."""


async def _disconnect(request):
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _exchange(process, payload):
    process.stdin.write(payload)
    await process.stdin.drain()
    process.stdin.close()
    response = bytearray()
    while chunk := await process.stdout.read(64 * 1024):
        if len(response) + len(chunk) > MAX_WORKER_RESPONSE_BYTES:
            raise WorkerFailure
        response.extend(chunk)
    if await process.wait() != 0:
        raise WorkerFailure
    return bytes(response)


async def _reap(process, tasks):
    # Kill the isolated POSIX process group. Numerical libraries cannot survive via descendants.
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        elif process.returncode is None:
            process.kill()
    except ProcessLookupError:
        pass
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    # Drain the killed transport as well as waiting for its exit, including when the pipe was full.
    await process.communicate()


class AnalysisExecutor:
    """Supervise a fresh worker, counting startup, calculation and output in its deadline."""

    def __init__(self, settings, *, command=WORKER_COMMAND):
        self.deadline_seconds = settings.analysis_timeout_seconds
        self.signing_key = settings.holdout_signing_key
        self.command = command

    async def run(self, request, path, body, *, dataset_id=None):
        deadline = time.monotonic() + self.deadline_seconds
        payload = body.model_dump(mode="json")
        envelope = {"path": path, "body": payload, "dataset_id": dataset_id}
        if path in _SIGNED_PATHS:
            envelope["signing_key"] = self.signing_key.hex()
        worker_input = json.dumps(envelope, allow_nan=False, separators=(",", ":")).encode("utf-8")
        env = {name: value for name, value in os.environ.items() if name in _WORKER_ENVIRONMENT}
        env.update(dict.fromkeys(_THREAD_LIMITS, "1"))
        process, tasks, complete = None, (), False

        try:
            async with asyncio.timeout_at(asyncio.get_running_loop().time() + max(0, deadline - time.monotonic())):
                process = await asyncio.create_subprocess_exec(
                    *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env=env, start_new_session=os.name == "posix",
                )
                exchange = asyncio.create_task(_exchange(process, worker_input))
                disconnect = asyncio.create_task(_disconnect(request))
                tasks = exchange, disconnect
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                if disconnect in done and exchange not in done:
                    request.state.operation_event = "client_disconnected"
                    return error_response(499, "client_disconnected", "The requester disconnected.")
                wire_result = exchange.result()
                code, separator, result = wire_result.partition(b"\n")
                if not separator or code not in (b"200", b"422", b"500"):
                    raise WorkerFailure
                try:
                    valid_object = isinstance(decode_json(result), dict)
                except (ValueError, RecursionError) as error:
                    raise WorkerFailure from error
                if not valid_object:
                    raise WorkerFailure
                if time.monotonic() >= deadline:
                    raise TimeoutError
                complete = True
                if code == b"500":
                    request.state.operation_event = "analysis_worker_failed"
                    return error_response(500, "internal_error", "Unable to complete the analysis.")
                return Response(result, status_code=int(code), media_type="application/json")
        except TimeoutError:
            request.state.operation_event = "analysis_timeout"
            return error_response(504, "analysis_timeout", "Analysis exceeded its execution deadline.")
        except (OSError, WorkerFailure):
            request.state.operation_event = "analysis_worker_failed"
            return error_response(503, "analysis_worker_failed", "The analysis worker could not complete the request.")
        finally:
            if complete:
                tasks[1].cancel()
                await asyncio.gather(tasks[1], return_exceptions=True)
            elif process is not None:
                await _reap(process, tasks)
