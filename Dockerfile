FROM python:3.12.14-slim-trixie@sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f AS python-base

FROM python-base AS dependency-builder
COPY requirements-lock.txt /build/requirements-lock.txt
RUN python -m venv /opt/lab
ENV PATH="/opt/lab/bin:$PATH"

FROM dependency-builder AS api-dependencies
RUN --mount=type=secret,id=pip_ca \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
    && pip install --no-cache-dir --no-compile --only-binary=:all: \
      --constraint /build/requirements-lock.txt fastapi numpy pandas scipy uvicorn yfinance \
    && pip check

FROM dependency-builder AS dashboard-dependencies
RUN --mount=type=secret,id=pip_ca \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
    && pip install --no-cache-dir --no-compile --only-binary=:all: \
      --constraint /build/requirements-lock.txt httpx pandas plotly pydantic scipy streamlit yfinance \
    && pip check

FROM python-base AS service-base
RUN groupadd --gid 10001 lab \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin lab
ENV PATH="/opt/lab/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 \
    HOME=/tmp XDG_CACHE_HOME=/tmp/cache MPLCONFIGDIR=/tmp/matplotlib MPLBACKEND=Agg
WORKDIR /app
COPY src /app/src
COPY tests/fixtures /app/tests/fixtures
ARG PORTFOLIO_REVISION=""
RUN if [ -n "$PORTFOLIO_REVISION" ]; then \
      printf '%s\n' "$PORTFOLIO_REVISION" | grep -Eq '^[0-9a-f]{40}$' \
      && printf '%s\n' "$PORTFOLIO_REVISION" > /app/src/_build_revision; \
    fi
USER 10001:10001

FROM service-base AS api
COPY --from=api-dependencies /opt/lab /opt/lab
EXPOSE 8765
CMD ["python", "-m", "uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8765", "--workers", "1", "--no-proxy-headers", "--no-access-log", "--limit-concurrency", "24", "--backlog", "32", "--timeout-keep-alive", "5", "--timeout-graceful-shutdown", "15"]

FROM service-base AS dashboard
COPY --from=dashboard-dependencies /opt/lab /opt/lab
COPY .streamlit/config.toml /app/.streamlit/config.toml
EXPOSE 8501
CMD ["python", "-m", "streamlit", "run", "src/dashboard/app.py", "--server.headless=true", "--server.address=0.0.0.0", "--server.port=8501", "--server.enableCORS=true", "--server.enableXsrfProtection=true", "--server.fileWatcherType=none", "--server.maxUploadSize=1", "--server.maxMessageSize=20", "--browser.gatherUsageStats=false"]
