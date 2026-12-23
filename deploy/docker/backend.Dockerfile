# syntax=docker/dockerfile:1
# Imagen del backend: API, migraciones (y en el futuro workers y scheduler).
# Contexto de build: raíz del repositorio.
#
# Entornos corporativos:
#   --build-arg HTTP_PROXY=… --build-arg HTTPS_PROXY=… --build-arg NO_PROXY=…
#   CAs adicionales (*.crt / *.pem, PEM) en deploy/certs/ o en la carpeta indicada con --build-arg CA_DIR=…
#   (relativa al contexto). Se instalan en el almacén del sistema y uv las usa (UV_SYSTEM_CERTS).

ARG PYTHON_IMAGE=docker.io/library/python:3.13-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13

FROM ${UV_IMAGE} AS uv

# --- Base común: Python + CAs adicionales en el almacén del sistema ---
FROM ${PYTHON_IMAGE} AS base
ARG CA_DIR=deploy/certs
COPY ${CA_DIR}/ /tmp/extra-certs/
RUN set -eu; \
    for f in /tmp/extra-certs/*.crt /tmp/extra-certs/*.pem; do \
      [ -f "$f" ] && cp "$f" "/usr/local/share/ca-certificates/$(basename "${f%.*}").crt"; \
    done; \
    rm -rf /tmp/extra-certs; \
    update-ca-certificates

# --- Construcción del entorno virtual ---
FROM base AS builder
COPY --from=uv /uv /usr/local/bin/uv
# UV_NO_CACHE permite forzar la descarga (p. ej. en la prueba de proxy).
ARG UV_NO_CACHE=false
ENV UV_SYSTEM_CERTS=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY backend/README.md ./
COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# --- Imagen final ---
FROM base AS runtime
LABEL org.opencontainers.image.title="cuadro-mando-backend" \
      org.opencontainers.image.source="https://github.com/bbaixauli/cuadro-mando"
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home --shell /usr/sbin/nologin app \
 && install -d -o 10001 -g 10001 /data/datasets
COPY --from=builder /app/.venv /app/.venv
COPY --chmod=0755 deploy/docker/backend-entrypoint.sh /usr/local/bin/entrypoint
# Sin \r: un clon de Windows con core.autocrlf=true lo deja en CRLF y el shebang «#!/bin/sh\r»
# no existe («exec /usr/local/bin/entrypoint: no such file or directory»).
RUN sed -i 's/\r$//' /usr/local/bin/entrypoint
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    CM_STORAGE__PATH=/data/datasets
WORKDIR /app
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-m", "cuadro_mando.healthcheck"]
ENTRYPOINT ["entrypoint"]
CMD ["api"]
