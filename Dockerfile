# Both base images are pinned by digest, and Python packages come from the
# hashed lock server/requirements.txt. docs/deployment.md has the monthly bump.

# --- Frontend build ---
FROM node:22-alpine@sha256:1314fb30ec37592d5845e5a160d522c0e680972aa534549940b8d73bde88481a AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# --- Python packages, into a venv with no pip of its own ---
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b AS packages
COPY server/requirements.txt /tmp/requirements.txt
# The lock includes the [mcp] extra, so FERMATA_MCP turns the Model Context
# Protocol server (#31) on without a rebuild; nothing imports it unless set.
RUN python -m venv --without-pip /venv \
 && pip --python /venv/bin/python install --no-cache-dir --require-hashes \
      --only-binary :all: -r /tmp/requirements.txt

# --- Runtime ---
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
# Nothing runs pip here, so it goes; the server runs as an ordinary user.
RUN python -m pip uninstall --yes --no-cache-dir pip \
 && useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin fermata
COPY --from=packages /venv /venv
# Fermata runs from its source folder (uvicorn imports from the working
# directory), so no build backend is fetched outside the lock.
COPY server/ /app/server/
COPY --from=web /web/dist /app/static
WORKDIR /app/server

# The commit and date GET /api/version reports; the image has no git to ask.
# e.g. --build-arg BUILD_COMMIT=$(git rev-parse --short HEAD) --build-arg BUILD_DATE=$(date -u +%Y-%m-%d)
ARG BUILD_COMMIT=dev
ARG BUILD_DATE=dev

ENV PATH=/venv/bin:$PATH \
    FERMATA_LIBRARY=/data/library \
    FERMATA_CONFIG=/data/config \
    FERMATA_WEB_DIST=/app/static \
    FERMATA_BUILD_COMMIT=$BUILD_COMMIT \
    FERMATA_BUILD_DATE=$BUILD_DATE

USER fermata
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health')" || exit 1

# --no-proxy-headers: otherwise uvicorn takes the peer from a client's X-Forwarded-For
# before proxy auth (authproxy.py, #16) checks it, so anyone could pose as the proxy.
# Startup refuses proxy auth without this flag.
CMD ["uvicorn", "fermata.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-proxy-headers"]
