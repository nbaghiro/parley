# The API and the Temporal worker share this image; Render starts each with its own command
# (render.yaml). Python 3.13 matches CI, and uv installs exactly what uv.lock pins.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies first, so a code change doesn't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .
RUN uv sync --frozen --no-dev

RUN useradd --create-home parley && chown -R parley /app
USER parley

# Render sets PORT for the web service; the worker ignores it. No --forwarded-allow-ips='*':
# with it uvicorn would take the left end of X-Forwarded-For as the client, which the caller
# writes, and the sign-in limits would key on it. They read CLIENT_IP_HEADER (app/limits.py).
# One process, no --workers: each workflow's signals stay in order only within one process
# (app.temporal.Bounded). --timeout-graceful-shutdown 15 stops waiting for open requests, such
# as a chat reply still streaming, 15 s after SIGTERM, so the 10 s drain of background signals
# (SHUTDOWN_DRAIN) still runs before Render's SIGKILL at 30 s (maxShutdownDelaySeconds), with
# 5 s left to close the database pools.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-proxy-headers --timeout-graceful-shutdown 15"]
