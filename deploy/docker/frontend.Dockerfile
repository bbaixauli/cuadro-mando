# syntax=docker/dockerfile:1
# Imagen del frontend: build de Vite servido por nginx sin privilegios, que hace de proxy
# inverso de /api y /health hacia el backend (API_UPSTREAM).
# Contexto de build: raíz del repositorio. Mismos argumentos de proxy y CA_DIR que el backend.

ARG NODE_IMAGE=docker.io/library/node:24-alpine
ARG NGINX_IMAGE=docker.io/nginxinc/nginx-unprivileged:1.29-alpine

FROM ${NODE_IMAGE} AS build
ARG CA_DIR=deploy/certs
COPY ${CA_DIR}/ /tmp/extra-certs/
# Bundle = CAs del sistema + adicionales; npm/Node lo usan vía NODE_EXTRA_CA_CERTS.
RUN set -eu; \
    cp /etc/ssl/certs/ca-certificates.crt /usr/local/share/ca-bundle.pem; \
    for f in /tmp/extra-certs/*.crt /tmp/extra-certs/*.pem; do \
      [ -f "$f" ] && { cat "$f"; echo; } >> /usr/local/share/ca-bundle.pem; \
    done; \
    rm -rf /tmp/extra-certs
ENV NODE_EXTRA_CA_CERTS=/usr/local/share/ca-bundle.pem \
    npm_config_update_notifier=false \
    npm_config_fund=false \
    npm_config_audit=false
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ${NGINX_IMAGE} AS runtime
LABEL org.opencontainers.image.title="cuadro-mando-frontend" \
      org.opencontainers.image.source="https://github.com/bbaixauli/cuadro-mando"
# NGINX_ENTRYPOINT_LOCAL_RESOLVERS: el entrypoint exporta NGINX_LOCAL_RESOLVERS (los DNS de
# /etc/resolv.conf) para que nginx vuelva a resolver el backend si cambia de IP.
ENV API_UPSTREAM=http://api:8000 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    NGINX_ENVSUBST_FILTER=^(API_UPSTREAM|NGINX_LOCAL_RESOLVERS)$
COPY deploy/nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/nginx-health"]
