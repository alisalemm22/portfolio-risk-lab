"""Check a running Compose project using only its bundled synthetic inputs."""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess

from src.api.advanced_demos import advanced_demos
from src.api.analysis import APP_VERSION, PREFIX, _analyze, analysis_routes
from src.api.market import market_demos
from src.api.strategies import strategy_demos, strategy_holdout_demo_prices


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
HOLDOUT = "/strategy/walk-forward/holdout"
PRIVATE = "private-synthetic-container-smoke-marker"
SERVICES = {"api": (8765, 2, 768, 64), "dashboard": (8501, 1, 512, 96)}

# Run the probe from the dashboard container to prove private DNS routing.
# The development signature stays inside the probe and never enters its output.
PROBE = """
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

opener = build_opener(ProxyHandler({}))
fixtures = json.load(sys.stdin)
origin = "http://api:8765/api/v1"

def call(path, method="GET", value=None, *, headers=None, expected=200):
    data = None if value is None else json.dumps(value, allow_nan=False).encode()
    request_headers = {} if headers is None else headers.copy()
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    request = Request(origin + path, method=method, data=data, headers=request_headers)
    try:
        response = opener.open(request, timeout=20)
    except HTTPError as error:
        response = error
    except (OSError, URLError) as error:
        raise SystemExit(f"Probe transport failure for {path} ({type(error).__name__}).") from None
    with response:
        if response.status != expected:
            raise SystemExit(f"Probe expected {expected} and received {response.status} for {path}.")
        return json.load(response), response.headers["X-Request-ID"]

result = {
    "live": call("/health")[0],
    "ready": call("/ready")[0],
    "demos": {},
}
catalog, _ = call("/datasets")
result["catalog"] = sorted(entry["id"] for entry in catalog["datasets"])
for demo in result["catalog"]:
    data, _ = call(f"/datasets/{demo}")
    bundled, _ = call(f"/datasets/{demo}/run", "POST")
    direct, _ = call(data["endpoint"].removeprefix("/api/v1"), "POST", data["request"])
    if demo == "reliability-v1":
        token = bundled["results"].pop("freeze_token")
        direct["results"].pop("freeze_token")
        result["holdout"], _ = call("/strategy/walk-forward/holdout", "POST", {
            "development": data["request"], "freeze_token": token, "holdout_prices": fixtures["holdout"],
        })
    result["demos"][demo] = {"metadata": data, "bundled": bundled, "direct": direct}

marker = fixtures["marker"]
portfolio = result["demos"]["portfolio"]["metadata"]["request"]
with_marker = {**portfolio, "provenance": {"kind": "synthetic", "source": marker}}
_, result["logged_request_id"] = call("/portfolio", "POST", with_marker, headers={"X-Request-ID": marker})
oversized, _ = call("/portfolio", "POST", {}, headers={"Content-Length": str(1024 * 1024 + 1)}, expected=413)
result["oversize_code"] = oversized["error"]["code"]
print(json.dumps(result, allow_nan=False))
"""


def command(parts, *, stdin=None, merged_output=False):
    return subprocess.run(
        parts, input=stdin, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merged_output else subprocess.PIPE,
        text=True, timeout=120, check=True,
    ).stdout


def runtime_limits(compose, service, cpus, memory, processes):
    probe = """
import json
import os
from pathlib import Path

group = Path("/sys/fs/cgroup")
files = ("cpu.max", "memory.max", "pids.max")
print(json.dumps([os.getuid(), *((group / name).read_text().strip() for name in files)]))
"""
    uid, cpu_max, memory_max, pids_max = json.loads(
        command([*compose, "exec", "-T", service, "python", "-c", probe]),
    )
    quota, period = cpu_max.split()
    check(uid == 10001, f"{service} runtime user differs.")
    check(quota != "max" and int(quota) == cpus * int(period) and memory_max == str(memory)
          and pids_max == str(processes), f"{service} resource limits are not enforced by cgroup v2.")


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def inspect_service(compose, service, shared):
    port, cpus, memory_mib, processes = SERVICES[service]
    container_id = command([*compose, "ps", "-q", service]).strip()
    check(container_id, f"{service} container is absent.")
    inspected, = json.loads(command(["docker", "inspect", container_id]))
    config = inspected["HostConfig"]
    check(inspected["State"]["Health"]["Status"] == "healthy", f"{service} container is unhealthy.")
    check(config["ReadonlyRootfs"] and config["Init"], f"{service} filesystem or init is unrestricted.")
    check("ALL" in config["CapDrop"] and "no-new-privileges:true" in config["SecurityOpt"],
          f"{service} privilege restrictions are missing.")
    check(config["NanoCpus"] == cpus * 10**9 and config["Memory"] == memory_mib * 2**20
          and config["MemorySwap"] == config["Memory"] and config["PidsLimit"] == processes,
          f"{service} CPU, memory, swap or process limit differs.")
    check(set(config["Tmpfs"]) == {"/tmp"}, f"{service} writable tmpfs differs.")
    tmpfs = set(config["Tmpfs"]["/tmp"].split(","))
    check({"size=32m", "nodev", "noexec", "nosuid"} <= tmpfs, f"{service} tmpfs protection differs.")
    check(inspected["Config"]["User"] == "10001:10001", f"{service} image runs as the wrong user.")
    runtime_limits(compose, service, cpus, memory_mib * 2**20, processes)
    bindings = config["PortBindings"]
    networks = inspected["NetworkSettings"]["Networks"]
    if service == "api":
        check(not bindings and len(networks) == 1, "The API is published or has an extra network.")
        network = next(iter(networks))
        check(json.loads(command(["docker", "network", "inspect", network]))[0]["Internal"],
              "The API network is not internal.")
        shared["network"] = network
        if os.getenv("PORTFOLIO_HOLDOUT_KEY_PATH"):
            mounts = [mount for mount in inspected["Mounts"] if mount["Destination"].startswith("/run/secrets/")]
            check(len(mounts) == 1 and mounts[0]["Destination"] == "/run/secrets/holdout_signing_key"
                  and not mounts[0]["RW"], "The API signing file is not mounted read-only.")
    else:
        check(set(bindings) == {f"{port}/tcp"} and len(bindings[f"{port}/tcp"]) == 1
              and bindings[f"{port}/tcp"][0]["HostIp"] == "127.0.0.1",
              "Dashboard is not published exclusively on IPv4 loopback.")
        check(shared["network"] in networks, "The dashboard is not attached to the private API network.")
        check(not inspected["Mounts"], "The dashboard has an unexpected file mount.")


def equal_result(observed, expected, location="results"):
    """Allow only small rounding differences from the container's numerical libraries."""
    if isinstance(expected, dict):
        check(isinstance(observed, dict) and observed.keys() == expected.keys(), f"Fields differ at {location}.")
        for key, value in expected.items():
            equal_result(observed[key], value, f"{location}.{key}")
    elif isinstance(expected, list):
        check(isinstance(observed, list) and len(observed) == len(expected), f"Length differs at {location}.")
        for index, (observed_item, expected_item) in enumerate(zip(observed, expected, strict=True)):
            equal_result(observed_item, expected_item, f"{location}[{index}]")
    elif isinstance(expected, float):
        check(type(observed) in (int, float) and math.isclose(observed, expected, rel_tol=1e-10, abs_tol=1e-10),
              f"Numerical value differs at {location}.")
    else:
        check(type(observed) is type(expected) and observed == expected, f"Value differs at {location}.")


def compare_report(observed, reference, context, *, holdout=False):
    # Private fixture-development signatures differ from a deployed signing key.
    expected = reference.model_dump(mode="json")
    expected["results"].pop("freeze_token", None)
    equal_result(observed["results"], expected["results"], context)
    for name in ("assumptions", "coverage", "warnings", "experiment", "application_version"):
        equal_result(observed[name], expected[name], f"{context}.{name}")
    for name in ("snapshot_sha256", "data_provenance"):
        equal_result(observed["reproducibility"][name], reference.reproducibility[name], f"{context}.{name}")
    if not holdout:
        check(observed["reproducibility"]["request_sha256"] == reference.reproducibility["request_sha256"],
              f"Request hash differs for {context}.")
    code = observed["reproducibility"]["code"]
    check(code["source_sha256"] == reference.reproducibility["code"]["source_sha256"],
          f"Source hashes differ for {context}.")
    if revision := os.getenv("PORTFOLIO_REVISION"):
        check(code["git_commit"] == revision, f"Installed revision differs for {context}.")


def financial_parity(observed, holdout_prices):
    key = sha256(b"synthetic local parity fixture").digest()
    routes = analysis_routes(key)
    demos = market_demos(FIXTURES) + strategy_demos(FIXTURES) + advanced_demos(FIXTURES)
    check(observed["catalog"] == sorted(demo for demo, _, _ in demos), "Bundled dataset catalog differs.")
    for demo, path, configuration in demos:
        schema, handler, _ = routes[path]
        request = schema.model_validate(configuration)
        values = observed["demos"][demo]
        check(values["metadata"]["endpoint"] == PREFIX + path
              and values["metadata"]["request"] == request.model_dump(mode="json", exclude_none=True),
              f"Bundled input differs for {demo}.")
        bundled = _analyze(handler, request, dataset_id=demo)
        direct = _analyze(handler, request)
        compare_report(values["bundled"], bundled, f"{demo}.bundled")
        compare_report(values["direct"], direct, f"{demo}.direct")
        if demo == "reliability-v1":
            holdout_schema, holdout_handler, _ = routes[HOLDOUT]
            holdout_request = holdout_schema.model_validate({
                "development": request.model_dump(mode="json"),
                "holdout_prices": holdout_prices,
                "freeze_token": bundled.results["freeze_token"],
            })
            compare_report(observed["holdout"], _analyze(holdout_handler, holdout_request), "holdout", holdout=True)
    print(f"Financial parity passed for {len(demos)} bundled demos, their direct endpoints, and frozen holdout.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-project", required=True)
    parser.add_argument("--compose-file", action="append", default=[])
    args = parser.parse_args()
    compose = ["docker", "compose", "--project-name", args.compose_project]
    for path in args.compose_file:
        compose.extend(["--file", path])
    try:
        common = {}
        for service in SERVICES:
            inspect_service(compose, service, common)
        print("Both containers are healthy, non-root, read-only and resource-limited. Only the dashboard is published.")
        prices = strategy_holdout_demo_prices(FIXTURES)
        try:
            observed = json.loads(command(
                [*compose, "exec", "-T", "dashboard", "python", "-c", PROBE],
                stdin=json.dumps({"holdout": prices, "marker": PRIVATE}),
            ))
        except subprocess.CalledProcessError as error:
            safe_detail = next((line for line in error.stderr.splitlines() if line.startswith("Probe ")), "")
            if safe_detail:
                raise ValueError(safe_detail) from None
            raise
        check(observed["live"] == {"status": "ok", "application_version": APP_VERSION}, "API liveness response differs.")
        check(observed["ready"] == {"status": "ready", "application_version": APP_VERSION}, "API readiness response differs.")
        check(observed["oversize_code"] == "request_too_large", "Oversized API request did not fail safely.")
        logs = command([*compose, "logs", "--no-color", "api"], merged_output=True)
        check(PRIVATE not in logs and f"request_id={observed['logged_request_id']}" in logs,
              "API log fields are missing or contain request data.")
        print("API health, oversized-request rejection and sanitized request-ID logging passed.")
        financial_parity(observed, prices)
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        if isinstance(error, subprocess.CalledProcessError):
            parser.exit(1, f"Container smoke command failed with exit code {error.returncode}. Check container health.\n")
        parser.exit(1, f"Container smoke failed: {error}\n")


if __name__ == "__main__":
    main()
