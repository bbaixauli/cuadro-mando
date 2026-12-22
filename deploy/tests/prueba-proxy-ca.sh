#!/usr/bin/env bash
# Prueba de imágenes detrás de un proxy con inspección TLS (MITM) y CA autofirmada.
#
# 1. Arranca mitmproxy, que reemplaza todos los certificados HTTPS por otros firmados con su propia CA.
# 2. Construye backend y frontend usando ese proxy y su CA (build args HTTP(S)_PROXY y CA_DIR).
#    Si uv/npm no confiaran en la CA, la descarga de dependencias fallaría.
# 3. Comprueba en el log de mitmproxy que el tráfico pasó por el proxy.
# 4. En ejecución: una imagen sin la CA falla por certificado no válido y funciona al montar la CA
#    en /certs (con sistema de ficheros de solo lectura, como en compose).
#
# Uso: deploy/tests/prueba-proxy-ca.sh   (CONTAINER_CLI=podman|docker, por defecto docker)
set -euo pipefail

CLI="${CONTAINER_CLI:-docker}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP_REL="deploy/tests/.tmp"
TMP="$ROOT/$TMP_REL"
PROXY_PORT="${PROXY_PORT:-18888}"
PROXY="http://127.0.0.1:$PROXY_PORT"
MITM="cm-prueba-mitm"
TAG="prueba-proxy"
MITM_IMAGE="${MITM_IMAGE:-docker.io/mitmproxy/mitmproxy:latest}"

log() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[31mFALLO: %s\033[0m\n' "$*" >&2; exit 1; }

cleanup() {
    "$CLI" rm -f "$MITM" >/dev/null 2>&1 || true
    rm -rf "$TMP"
}
trap cleanup EXIT

cleanup
mkdir -p "$TMP/ca"

log "Arrancando mitmproxy en $PROXY"
"$CLI" run -d --name "$MITM" -p "127.0.0.1:$PROXY_PORT:8080" "$MITM_IMAGE" \
    mitmdump --set flow_detail=1 >/dev/null
for _ in $(seq 1 30); do
    if "$CLI" exec "$MITM" test -f /home/mitmproxy/.mitmproxy/mitmproxy-ca-cert.pem 2>/dev/null; then
        break
    fi
    sleep 1
done
"$CLI" exec "$MITM" cat /home/mitmproxy/.mitmproxy/mitmproxy-ca-cert.pem > "$TMP/ca/mitmproxy.crt"
grep -q "BEGIN CERTIFICATE" "$TMP/ca/mitmproxy.crt" || fail "no se pudo obtener la CA de mitmproxy"

build() {
    local name="$1"
    log "Construyendo $name a través del proxy"
    "$CLI" build --network host --no-cache \
        --build-arg HTTP_PROXY="$PROXY" --build-arg HTTPS_PROXY="$PROXY" \
        --build-arg NO_PROXY="" --build-arg CA_DIR="$TMP_REL/ca" --build-arg UV_NO_CACHE=1 \
        -f "$ROOT/deploy/docker/$name.Dockerfile" -t "localhost/cuadro-mando-$name:$TAG" "$ROOT"
}
build backend
build frontend

log "Comprobando que las descargas pasaron por el proxy"
flows="$("$CLI" logs "$MITM" 2>&1)"
grep -qE "files\.pythonhosted\.org|pypi\.org" <<<"$flows" || fail "uv no usó el proxy"
grep -q "registry.npmjs.org" <<<"$flows" || fail "npm no usó el proxy"
echo "ok: PyPI y npm pasaron por el proxy con la CA autofirmada"

check='import urllib.request; urllib.request.urlopen("https://pypi.org/simple/", timeout=30); print("conexión TLS válida")'
run() { "$CLI" run --rm --network host -e HTTPS_PROXY="$PROXY" -e NO_PROXY="" "$@" python -c "$check"; }

log "Imagen construida con la CA (CA_DIR): debe funcionar sin montar nada"
run "localhost/cuadro-mando-backend:$TAG"

log "Imagen sin la CA: debe fallar la verificación del certificado"
"$CLI" build --network host -q -f "$ROOT/deploy/docker/backend.Dockerfile" \
    -t "localhost/cuadro-mando-backend:$TAG-sinca" "$ROOT" >/dev/null
if out="$(run "localhost/cuadro-mando-backend:$TAG-sinca" 2>&1)"; then
    fail "la conexión debería haber fallado sin la CA"
fi
grep -q "CERTIFICATE_VERIFY_FAILED" <<<"$out" || fail "error inesperado: $out"
echo "ok: sin la CA la conexión se rechaza (CERTIFICATE_VERIFY_FAILED)"

log "Imagen sin la CA con la CA montada en /certs: debe funcionar (carga en ejecución)"
run -v "$TMP/ca:/certs:ro" --read-only --tmpfs /tmp "localhost/cuadro-mando-backend:$TAG-sinca"

"$CLI" rmi -f "localhost/cuadro-mando-backend:$TAG" "localhost/cuadro-mando-backend:$TAG-sinca" \
    "localhost/cuadro-mando-frontend:$TAG" >/dev/null 2>&1 || true
log "Prueba de proxy y CA superada"
