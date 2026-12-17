# Container deployment and operations

## Start a local demonstration

Use Docker Engine with Compose v2. From a repository checkout, run:

```sh
docker compose up --build --wait
docker compose ps
```

Open `http://127.0.0.1:8501`. The repository includes all data for the
synthetic examples. The first build pulls the pinned Python image and
installs locked Python packages and pinned updates from Debian's signed
security repository. The demonstration requires no market-data network access.
Use `docker compose down` to stop it. Set `PORTFOLIO_DASHBOARD_PORT` if
another service occupies port 8501.

From a clean checkout, pass `PORTFOLIO_REVISION="$(git rev-parse HEAD)"`
to `docker compose up --build --wait` to stamp the images with the source
revision. An installed API without Git reports that declared revision if
supplied. It always computes source hashes from the actual files.

```mermaid
flowchart LR
    Browser["Browser on loopback or via an authenticated SSH tunnel"]
    Browser -->|HTTP and WebSocket| UI["Streamlit dashboard on local host port 8501"]
    UI -->|Server-side request on private network| API["FastAPI schema, rate and admission limits"]
    API -->|Bounded private child process| Engine["Existing offline financial engines"]
    Key["Read-only mounted signing key in production"] --> API
    API --> Logs["Request ID, operation, result status, duration"]
```

The dashboard is the only published service. The API has no host port and
joins only the internal Compose network. Both services use non-root users,
a read-only root filesystem, dropped Linux capabilities, and
`no-new-privileges`. Each has a 32 MiB writable `/tmp` tmpfs with
`nodev,nosuid,noexec`. The API receives 2 CPUs, 768 MiB and 64 PIDs.
The dashboard receives 1 CPU, 512 MiB and 96 PIDs. The container smoke
reads the effective limits from cgroup v2 inside both containers. On
rootless Docker the host needs to delegate CPU, memory and PID controllers.

## Deployment key and controlled access

The default local demo uses an ephemeral key. Deploy with the second
Compose file to require a persistent key. Generate the key outside the
repository and keep the parent directory accessible only to its operator:

```sh
install -d -m 0700 "$HOME/.config/portfolio-risk-lab"
export PORTFOLIO_HOLDOUT_KEY_PATH="$HOME/.config/portfolio-risk-lab/holdout.key"
(umask 077; set -C; openssl rand -hex 32 > "$PORTFOLIO_HOLDOUT_KEY_PATH")
chmod 0444 "$PORTFOLIO_HOLDOUT_KEY_PATH"
docker compose -f compose.yaml -f compose.deploy.yaml up --build --wait
```

If the key already exists, keep it and start Compose with that path.
The example permits the container's non-root UID to read the mounted
file. The private parent directory protects it on the host. If your
deployment can assign file ownership or an ACL for the container UID,
use narrower read permissions. Standalone Compose file-backed secrets
use a read-only bind mount. Verify file ownership and access on the
actual host. The mounted secret stays out of image layers and environment
values. Production startup rejects missing, malformed, or ambiguous keys.

An ordinary backend restart with the same key preserves existing freezes
when the development calculation and inputs still match. To rotate,
generate a fresh key in the same private directory, set its readable
mode, atomically replace the file, then recreate the API container so
Compose mounts the new file. For example:

```sh
replacement=$(mktemp "${PORTFOLIO_HOLDOUT_KEY_PATH}.XXXXXX")
openssl rand -hex 32 > "$replacement" &&
  chmod 0444 "$replacement" &&
  mv "$replacement" "$PORTFOLIO_HOLDOUT_KEY_PATH" &&
  docker compose -f compose.yaml -f compose.deploy.yaml up -d --force-recreate --wait api
```

Previous signatures become invalid after rotation. Users rerun strategy
development to create a valid freeze. Tokens have no time-based expiration.
Dashboard session state is in memory. A dashboard restart clears its
sessions even when an API signing key persists.

### Access from another computer

A practical low-cost option is a small Linux VM with about 2 vCPUs and
4 GiB of RAM and a private or allowlisted SSH endpoint. The same workflow
runs on an existing machine. Install Docker and Compose, keep the published
dashboard port bound to the host loopback, and grant access only to named
users with SSH keys. On a reviewer's computer:

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8501:127.0.0.1:8501 demo-user@demo-host
```

The reviewer opens `http://127.0.0.1:8501` locally. SSH authenticates
and encrypts the tunnel, including the Streamlit WebSocket. Use a
dedicated host or one where local accounts are trusted. For a dedicated
reviewer account, apply an SSH server policy such as the following.

```text
Match User demo-user
    AllowTcpForwarding local
    PermitOpen 127.0.0.1:8501
    MaxSessions 0
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    AllowAgentForwarding no
    X11Forwarding no
```

Validate the policy with `sshd -t` before reloading SSH. Keep both
application ports closed on external interfaces.
Streamlit's cross-site request protections remain enabled. The API
ignores forwarded client IP headers and production CORS is empty by
default. The application has no account system or per-user API quotas.

No public-facing Compose configuration is provided. A separate public
deployment would require an authenticated HTTPS reverse proxy with
WebSocket forwarding, explicit trusted proxy boundaries, cross-site
protection, body and connection limits, and appropriate headers.
Expose only the dashboard through that boundary and keep analysis
endpoints private.

## Configuration and resource budgets

| Variable | Purpose and default |
|---|---|
| `PORTFOLIO_DASHBOARD_PORT` | Published host loopback port, 8501 |
| `PORTFOLIO_DASHBOARD_API_URL` | Trusted dashboard-side API origin. Compose uses `http://api:8765` |
| `PORTFOLIO_REVISION` | Optional 40-character lowercase Git commit at image build time |
| `PORTFOLIO_API_MODE` | `development` for a local demo or `production` in the deployment overlay |
| `PORTFOLIO_HOLDOUT_KEY_PATH` | Host file for the deployment overlay, outside the checkout |
| `PORTFOLIO_API_HOLDOUT_KEY_FILE` | Mounted file in the API. One 64-character hexadecimal key |
| `PORTFOLIO_API_HOLDOUT_KEY` | Legacy development-only key of at least 32 bytes. Use at most one key source |
| `PORTFOLIO_API_ANALYSIS_CONCURRENCY` | Simultaneous analyses, default 2, range 1–4 |
| `PORTFOLIO_API_ANALYSIS_TIMEOUT_SECONDS` | Analysis deadline, default 10 seconds, range 1–12 seconds |
| `PORTFOLIO_API_ANALYSIS_RATE_PER_MINUTE` | Requests per direct network peer per minute, default 120, range 1–600 |
| `PORTFOLIO_API_CORS_ORIGINS` | Comma-separated exact origins when needed. Empty in production by default |

Direct API clients and dashboard submissions pass through the same
admission controls. Slots are shared across analysis operations and
bundled demos. Saturated requests receive a controlled response without
entering a wait queue. All dashboard sessions share the dashboard service's
API peer quota. The API also has a global rolling rate cap of four times
the peer limit. Rate and concurrency limits are process-local, so the
Compose API runs one server process. Multiple replicas would need a
shared admission plan.

The API caps request JSON at 1 MiB, with a separate 5-second body-read
limit and the existing model limits. Streamlit uploads are capped at
1 MiB per file and assembled analysis requests remain subject to the API
limit. The API runs each admitted calculation in a short-lived process.
It kills and reaps the process on deadline so CPU-bound work stops.
Isolation costs a process start and calculator import per analysis.
Calibrate limits against realistic workloads before using a slower host
or increasing concurrent memory-heavy calculations. The dashboard
waits long enough to receive the server's timeout response and uses
bounded transport timeouts. An HTTP timeout by itself provides no CPU
cancellation. CI uses the same single-threaded numerical settings as the
workers for strict direct-engine comparisons. The container parity
check allows a numerical difference up to `1e-10` in its relative and
absolute comparisons and compares statuses, report structure, and hashes
exactly.

## Health and troubleshooting

| Signal | What to check |
|---|---|
| API `GET /api/v1/health` | Process liveness and application version |
| API `GET /api/v1/ready` | Configuration and synthetic fixture catalog are initialized |
| Dashboard `GET /_stcore/health` | Streamlit transport is serving. Compose also waits for API readiness at startup |
| 408 or 413 | Request body arrived beyond the read or byte limit |
| 429 or 503 | Rate limit, full analysis capacity, or a worker failure. Check the response error code and `Retry-After` if present |
| 504 | Analysis reached the hard deadline. Verify worker cleanup and retry only with a suitable workload or budget |
| Invalid freeze | Confirm the same key, development request, and calculation revision. Rerun development after rotation |

Use `docker compose ps` and `docker compose logs --tail=50 api dashboard`.
Review the API's request ID, static route name, status, elapsed time,
operational event, and version to diagnose a failure. Logs omit request
and response bodies, financial data, credentials, and tokens. When the
backend returns, select **Check backend** and explicitly rerun the desired
analysis. Streamlit retains uploads, completed output and freeze state in
the user's session. Report bytes travel over that session's WebSocket
and the browser creates a short-lived download. The app does not place
user exports at shared HTTP media URLs or automatically retry analyses.

## Deployment security checklist

- Verify only the dashboard is published, and only on host loopback.
  Keep SSH keys and forwarding permissions scoped to named reviewers.
- Use production mode and test readiness with the intended secret
  mount. Keep the key out of the checkout, build context and log output.
- Verify cgroup limits and the read-only settings on the target host.
  Confirm overload, deadline, and restart recovery before sharing access.
- Run the offline suite, container parity script, browser smoke, and
  vulnerability scans on the deployment revision. Review scan findings
  and keep the host OS, Docker engine and pinned images updated.
- Use synthetic or approved user-provided data. Keep regulated or
  licensed holdings data outside the repository and build context.

## Reproduce a result

1. Open **Portfolio overview**. The bundled 66-session result displays
   6.61% cumulative return, 4.80% annualized volatility, a 5.12 Sharpe
   ratio, and −2.70% maximum drawdown.
2. Run the synthetic examples on the other pages. In **Strategy
   reliability**, run development and then **Score demo holdout**.
3. In **Export and provenance**, download the JSON and a CSV. Inspect
   coverage, assumptions and snapshot hashes. The JSON omits the freeze
   token. CSV escapes spreadsheet formulas in untrusted text.
4. Run the parity and browser checks from the locked Python environment
   against the running Compose project. Use the same Compose file
   options that you used at startup.

```sh
python -m scripts.container_smoke --compose-project portfolio-risk-lab
python scripts/dashboard_smoke.py --compose-project portfolio-risk-lab
```

Install Playwright and Chromium as described in the
[dashboard handover](dashboard.md). For the production overlay, add
`--compose-file compose.yaml --compose-file compose.deploy.yaml`
to both commands and `--persistent-freeze` to the browser command.
The browser check briefly stops and restarts the API of the named
project. Use a dedicated verification instance.

The offline regression suite uses `python -m unittest discover -v`.
Use `python -m pip_audit --no-deps --disable-pip -r requirements-lock.txt`
with the CI-pinned pip-audit version for dependency advisories.
Run `bash scripts/scan_images.sh <report-directory>` after building
to obtain Trivy reports. The image check blocks all critical findings
and high findings with a listed fix. CI archives the complete reports for
90 days. Reported severity and fix availability depend on the advisory
database at scan time. See the [security audit](security-audit.md) for the
package-level exposure review.
When Debian supersedes one of the pinned OS package versions, update the
pin or rebuild from a newer verified base and rerun the deployment checks.

Portfolio analytics and historical replay use adjusted closes. Strategy
execution requires unadjusted, corporate-action-free bars and preserves
execution costs. Reverse stress feasibility and numerical failure remain
distinct, and covariance-adjusted shock distance conveys no probability.
ETF reports preserve identified equity, known non-equity and unresolved
allocations. Incomplete coverage can make whole-portfolio P&L unavailable.
Synthetic fixtures establish numerical parity and make no claim about
market prices, historical issuer mappings, or future investment outcomes.
