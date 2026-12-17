# Security and operational audit

The supported deployment keeps the API private, publishes a loopback dashboard and uses a trusted SSH access boundary when a remote demonstration is needed. The threat model covers malformed data, untrusted spreadsheet fields, resource exhaustion, accidental disclosure and faults in a research worker. Base-image advisories and host configuration remain part of the deployment risk. [Operating configuration](deployment.md)

## Verified controls

| Boundary | Review and evidence |
| --- | --- |
| HTTP and analysis admission | The API limits body bytes and receive time before decoding, rejects ambiguous JSON and limits model work. Pydantic validates the endpoint schemas. The bounded process-local peer/global limits and two default slots apply to direct API calls as well as dashboard calls. Tests exercise oversized and malformed bodies, slow requests, rate limits and saturation. [Ingestion](../src/api/ingestion.py) · [Boundary tests](../tests/test_api_boundary.py) |
| CPU deadlines and subprocess lifecycle | A child process handles each admitted analysis with numerical thread caps. Timeout, disconnected client, cancellation and worker failure clean up the child and free the slot. Phase 6 validates worker JSON with the same strict decoder as incoming JSON and treats a malformed worker result as a controlled failure. New tests cover duplicate keys, non-finite output and cancellation with PID exit and slot recovery. [Executor](../src/api/operational.py) · [Operational tests](../tests/test_api_operations.py) |
| Requests, logs and secrets | Logs contain a generated request ID, operation, status and timing. Error handling returns stable messages without raw payloads, traceback or stderr. Production requires a valid 32-byte hex key in a read-only mounted file. Development generates an ephemeral key by default. On ordinary API restart, the same key preserves a valid freeze. Replacing the key invalidates previous freezes. [Settings](../src/api/settings.py) · [Operations and rotation](deployment.md#deployment-key-and-controlled-access) |
| Holdout integrity | The server authenticates the signed freeze for the exact development request, recomputes the development result and checks its hash before scoring held-out rows. Development has its own request and the dashboard invalidates stale freezes. This establishes the app's chronology. Users can view outside data independently. [Protocol](backend-api.md#frozen-holdout-sequence) · [API tests](../tests/test_api.py) |
| Uploads, browser isolation and exports | Files become bounded in-memory CSV or JSON, with no user-selected paths or remote fetch URLs. User reports and freezes are session scoped. Browser tests attempt a second-session report fetch and check that a private upload and holdout controls stay isolated. CSV prefixes hazardous spreadsheet text, JSON removes secret-like fields, and report downloads use browser-scoped blob URLs. [Data I/O](../src/dashboard/data_io.py) · [Browser checks](../scripts/dashboard_smoke.py) |
| Container and network scope | Hosted verification checks both services' actual CPU, memory and PID cgroups, non-root IDs, read-only root, restricted tmpfs and the private API network. The API ignores forwarded addresses. Streamlit keeps its cross-site and WebSocket protections. The container has no Docker socket, raw market files or credentials. [Compose](../compose.yaml) · [Deployment checks](../scripts/container_smoke.py) |

Rate and concurrency limits are process-local, and dashboard sessions share the dashboard's network peer limit. A worker is isolated for resource control and fault cleanup and shares the service identity and container. Neither the app nor Compose establishes an account system. Keep the operator-facing service behind the documented SSH boundary. Public use would require a verified authentication, transport and quota boundary. [Deployment limits](deployment.md#configuration-and-resource-budgets)

## Image and dependency scan findings

Per-image counts from the original Phase 5C full Trivy reports and the Phase 6 integration rehearsal. Trivy records one package finding per row, so one advisory can be counted for several installed packages.

| Severity | Phase 5C API and dashboard, each | Phase 6 API and dashboard, each |
| --- | ---: | ---: |
| Critical | 0 | 0 |
| High | 49, no listed fix | 49, no listed fix |
| Medium | 60 | 60 |
| Low | 70, 2 with fixes | 68 |
| Unknown | 22, 2 with fixes | 20 |

Exact signed Debian updates to `login.defs` and `passwd` removed the four actionable low/unknown findings per image. Existing pinned OpenSSL, glibc and Zstandard updates were preserved. Pip-audit reported **no known vulnerabilities** for the locked Python dependency set during the rehearsal. The fresh containers and browser workflows passed after the updates. Counts describe the scan database at the time of the run. [Original Phase 5C run](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49705896196) · [Phase 6 rehearsal with archived original, fresh image and Python reports](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49709133146)

| Installed package family | High rows per image | Practical exposure and mitigation |
| --- | ---: | --- |
| util-linux, bsdutils, login, mount and related libraries | 36 | Four advisories appear across nine packages. The service path only runs Python servers and workers. In the tested configuration containers run unprivileged without mount capabilities or a host socket. The packages still ship in the signed base. |
| SQLite | 4 | A native library is installed. The app exposes no SQL endpoint or user database import. CSV/JSON parsing and in-memory analysis keep data out of database-opening operations. |
| ncurses and terminfo | 4 | Runtime libraries and data are installed. The services run without interactive terminal input or runtime terminal definitions from users. |
| libsystemd and libudev | 2 | These libraries are present. No systemd login manager or host device-management service is started or mounted. |
| libacl, dpkg and perl-base | 3 | The application does not accept host ACL operations, package installation or Perl programs through its research inputs. Non-root execution, read-only filesystem and the restricted worker remain part of the boundary. |

The full artifacts list each package, version, advisory ID and fix field. Phase 6 CI preserves the original Phase 5C artifacts alongside fresh unfiltered results for 90 days. The release gate fails on **every critical finding** regardless of fix availability, a high finding with a published fix, or a missing OS inventory. Unfixed highs stay visible and require a fresh exposure review if packages, deployment boundaries or vendor assessments change. No supported update for the 49 high rows was listed at review time. Follow the signed Debian updates and rerun scans and parity tests when changing the base. Scan success establishes only that the configured gate passed. [Scanner policy](../scripts/image_scan_summary.py) · [CI workflow and current results](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks)
