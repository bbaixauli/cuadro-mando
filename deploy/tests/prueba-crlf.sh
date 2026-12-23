#!/usr/bin/env bash
# Prueba de la imagen del backend construida desde un clon de Windows (core.autocrlf=true).
#
# Copia los ficheros versionados a un contexto temporal, pasa TODOS los de texto a CRLF (como los
# deja Git para Windows) y comprueba que la imagen arranca: el entrypoint no puede fallar con
# «exec /usr/local/bin/entrypoint: no such file or directory» (shebang «#!/bin/sh\r»).
#
# Uso: deploy/tests/prueba-crlf.sh   (CONTAINER_CLI=podman|docker, por defecto docker)
set -euo pipefail

CLI="${CONTAINER_CLI:-docker}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
TAG="cuadro-mando-backend:prueba-crlf"

log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[31mFALLO: %s\033[0m\n' "$*" >&2; exit 1; }
cleanup() {
    "$CLI" rmi -f "$TAG" >/dev/null 2>&1 || true
    rm -rf "$TMP"
}
trap cleanup EXIT

log "Contexto con finales de línea CRLF en $TMP"
cd "$ROOT"
git ls-files -z -- backend deploy/docker deploy/certs .dockerignore |
    xargs -0 -I{} cp --parents {} "$TMP"
git ls-files -z --eol -- backend deploy/docker |
    tr '\0' '\n' | awk '$1 == "i/lf" {print $NF}' |
    while read -r f; do sed -i 's/$/\r/' "$TMP/$f"; done
head -c 12 "$TMP/deploy/docker/backend-entrypoint.sh" | od -c | grep -q '\\r' ||
    fail "el entrypoint del contexto no está en CRLF"

log "Construyendo la imagen del backend"
"$CLI" build -q -f "$TMP/deploy/docker/backend.Dockerfile" -t "$TAG" "$TMP" >/dev/null

log "Arrancando el entrypoint"
salida="$("$CLI" run --rm "$TAG" db --help 2>&1)" || fail "la imagen no arranca: $salida"
printf '%s\n' "$salida" | grep -q "upgrade" || fail "salida inesperada: $salida"
log "Correcto: la imagen construida desde CRLF arranca"
