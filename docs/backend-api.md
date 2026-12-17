# Portfolio Risk & Resilience Lab API

Phase 5A is an offline application backend. Its versioned routes accept
in-memory JSON and call the same financial engines as the research CLIs.

## Architecture

```mermaid
flowchart LR
    Client["Dashboard or private API client"] --> Admission["Rate and concurrency limits"]
    Admission --> Boundary["Byte limit, body deadline, and strict JSON"]
    Boundary --> Schema["FastAPI routes and Pydantic schemas"]
    Schema --> Worker["Isolated analysis process with execution deadline"]
    Worker --> Services["Market, strategy, and advanced services"]
    Services --> Ingestion["In-memory snapshots and calendar checks"]
    Ingestion --> Engines["Existing financial research engines"]
    Engines --> Report["Results, assumptions, coverage, and hashes"]
    Fixtures["Fixed bundled synthetic fixtures"] --> Schema
    Signing["Persistent secret file or ephemeral local signing key"] --> Services
```

`src/api/app.py` is the composition root. `schemas.py` and the service
modules describe the request types. `errors.py` handles public errors,
`settings.py` reads process settings, and `ingestion.py` converts
validated tables and calculates canonical input hashes. The adapters
live in `market.py`, `strategies.py`, and `advanced.py`. The legacy CLI
entry points retain their own file-based research workflows.

## Local setup

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000 \
  --no-proxy-headers --no-access-log
```

The dependency lock pins the tested direct and transitive packages for
CPython 3.12 on Linux. `requirements.txt` records the direct dependencies.
GitHub Actions installs the lock and runs `python -m unittest discover -v`
with offline financial fixtures. Start the server from a repository
checkout containing `tests/fixtures`, which supplies the bundled examples.

Swagger UI is at `http://127.0.0.1:8000/docs`. It uses FastAPI's standard
browser assets, which are loaded from a CDN. The OpenAPI document at
`http://127.0.0.1:8000/openapi.json` and all calculations are available without
market-data access. Swagger includes runnable synthetic requests for the
analysis routes that can run independently.

## Endpoint reference

Paths here are relative to `/api/v1`. Analysis routes accept JSON POST
requests. Use `GET /datasets/{id}` to get the corresponding sample body.

| Method and path | Purpose | Example dataset |
|---|---|---|
| GET `/health`, `/ready`, `/version` | Liveness, readiness, version, and runtime metadata | |
| GET `/datasets`, `/datasets/{id}` | List examples or retrieve one request | |
| POST `/datasets/{id}/run` | Run a fixed bundled request with no overrides | |
| POST `/portfolio` | Returns, annualized volatility, Sharpe and drawdown | `portfolio` |
| POST `/strategy/backtest` | Moving-average signals, orders, net results, and benchmark | `strategy-v1` |
| POST `/strategy/walk-forward/development` | Evaluate folds and sign the frozen development run | `reliability-v1` |
| POST `/strategy/walk-forward/holdout` | Verify the freeze and score the designated holdout | See sequence below |
| POST `/risk/attribution` | Covariance, asset contributions, and concentration | `attribution` |
| POST `/stress/historical` | Replay declared exposures over dated windows | `historical-stress` |
| POST `/stress/factors` | Estimate exposures and apply forward factor shocks | `factor-shocks` |
| POST `/stress/reverse` | Solve loss targets and verify results through forward pricing | `reverse-stress` |
| POST `/etf/exposure` | Look through holdings and calculate underlying equity issuer overlap | `etf-exposure` |
| POST `/etf/shocks` | Apply issuer and sector shocks to identified exposures | `etf-shocks` |

### Verified request and response examples

Get the full request for direct submission, or run the bundled version
with a server-verified synthetic provenance label:

```sh
api=http://127.0.0.1:8000/api/v1
curl -fsS "$api/datasets/portfolio" | jq '.request' > /tmp/portfolio-request.json
curl -fsS "$api/portfolio" -H 'Content-Type: application/json' \
  --data-binary @/tmp/portfolio-request.json
curl -fsS -X POST "$api/datasets/portfolio/run" \
  | jq '{cumulative_return: .results.cumulative_return,
         classification: .reproducibility.data_provenance.classification,
         application_version}'
```

The final command returns these fields from the full response:

```json
{
  "cumulative_return": -0.0025000000000000577,
  "classification": "synthetic",
  "application_version": "1.0.0"
}
```

Every analysis returns `results`, `assumptions`, `coverage`, `warnings`,
`experiment`, `reproducibility`, and `application_version`. Reproducibility
includes canonical JSON hashes of the input and snapshots, source hashes,
Git revision, and dependency versions. Raw arrays and freeze tokens stay
out of echoed experiment settings. Send decimals for return fractions.
A regular submitted body is `user_provided` and independently
`unverified`. The optional `provenance` declaration records whether the
caller considers it synthetic or historical market data and its stated source.
Expected-session validation checks alignment with the supplied calendar,
and is separate from verifying where the data came from.

### Frozen holdout sequence

1. Submit development bars, the parameter grid, and the anticipated holdout
   range and count to `/strategy/walk-forward/development`.
2. Save `results.freeze_token` and the original development body. The token
   authenticates the request and the digest of the selected results.
3. Submit that same body under `development`, the token under
   `freeze_token`, and the separate `holdout_prices` table to
   `/strategy/walk-forward/holdout`. The application verifies the signature,
   recomputes the original selection, and validates the holdout dates before
   scoring the held prices. When supplied, the expected calendar also binds
   every holdout session.

The bundled development body is `GET /datasets/reliability-v1`. For its
corresponding holdout, convert the local
`tests/fixtures/reliability_v1_holdout.csv` to
`{"dates": [...], "columns": {"Open": [...], "Close": [...]}}`.
Holdout prices never participate in the development search. The protocol
can verify the supplied split but cannot enforce a researcher's decision
to leave the holdout unseen. Tokens are stateless and direct signers are
shareable across workers via an explicitly configured secret.

### Local import of official ETF disclosures

1. Download a dated disclosure to your own machine from an issuer or
   regulatory source for which you have data access and reuse rights.
   Keep effective dates and publication dates distinct. Leave a missing
   publication date blank and check the as-of result for unresolved exposure.
2. Map it locally to the documented Phase 4 CSV schema. Preserve the
   whole-fund denominator, stable issuer and security mappings, source,
   and provenance. Check coverage and missing weights before analysis.
3. Use the existing CSV parser locally to build the JSON `holdings` array,
   replacing blanks in nullable fields with JSON null:

```python
from pathlib import Path
import json
from src.etf_research import read_holdings_snapshot

rows = read_holdings_snapshot(Path("normalized-holdings.csv").read_bytes())
holdings = [{key: (None if value == "" else value) for key, value in row.items()} for row in rows]
Path("holdings.json").write_text(json.dumps(holdings, allow_nan=False), encoding="utf-8")
```

Place the array in the `holdings` field of a request for `/etf/exposure`
or `/etf/shocks`, along with local weights, security definitions, and the
as-of date. The API checks the chosen publication dates, and issuer mappings
and their own history remain unverified. No missing ETF exposures are
inferred. The earlier attempts to fetch official SPY and QQQ disclosures
remain unverified, so the bundled ETF requests use synthetic figures.

## Security and resource limits

- Bodies must be uncompressed UTF-8 JSON. The transport rejects duplicate
  keys, non-finite JSON numbers, nesting beyond 32 containers, and
  bodies over 1 MiB, including streamed bodies. Invalid JSON yields 400,
  oversized bodies 413, unsupported media or encoding 415, and invalid
  schemas or financial inputs 422.
- Request models reject additional fields. The service accepts inline data
  or a fixed, server-owned demo ID. It neither opens a caller-supplied
  path nor fetches a caller-supplied URL. Data and calculations are
  scoped to the request. Unexpected failures return a generic 500 envelope
  without paths or stack traces. This is a sample response to a malformed body:

```json
{
  "error": {
    "code": "invalid_json",
    "message": "Use valid UTF-8 JSON with unique fields and finite numbers.",
    "details": []
  }
}
```

- Tables allow up to 1,000 rows and 24 columns, and expected calendars up to
  2,000 dates. Strategy development allows at most 12 folds, 128 trials
  including refit, and four alternative cost cases. Attribution, historical
  stress, and ETF expansion also cap aggregate work. Factor models allow
  up to eight factors and reverse stress up to eight loss targets, with
  bounded window and constraint alternatives. ETF requests allow at most
  5,000 holding rows and five fund layers, subject to the transport and
  expansion limits.
- By default, development CORS admits only the exact localhost and
  loopback origins on port 5173, without credentials. Production starts
  with an empty allowlist. `PORTFOLIO_API_CORS_ORIGINS` can set exact
  HTTP(S) origins if a separate trusted frontend requires them.
- Analysis requests are rate limited and admitted only when an execution
  slot is available. An expired execution deadline terminates and reaps
  the isolated calculation process. Request-ID logs omit request data
  and credentials. See the [deployment guide](deployment.md) for
  deadlines, status codes, production signing keys, and operating limits.
- The Docker API is private. Access to a shared demonstration is enforced
  by the host SSH boundary. The API and Streamlit have no built-in user
  authentication.

## Financial handover

Portfolio, attribution, and historical replay use the established
adjusted-close convention. Strategy requests require explicitly declared
unadjusted open and close data without corporate actions. The two conventions
should not be mixed. Factor and reverse stress estimates are conditional
single-period models. ETF shocks apply only to identified issuers with the
existing coverage and precedence rules. The backend performs no live market
ingestion, FX conversion, dividend simulation, or portfolio execution beyond
the stated research-engine behavior.

Undefined statistics and unavailable values remain JSON null. A reverse
stress result that is infeasible or has a numerical failure is a valid
analysis outcome with its own status within `results`. An incomplete ETF
result reports unresolved weights and may omit whole-portfolio P&L. The
backend leaves interpretation of these outcomes to the caller.
