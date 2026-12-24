#!/usr/bin/env bash
# Prueba de humo del stack de compose: construye, levanta, comprueba endpoints, lanza las pruebas
# E2E contra él y lo para.
#
# Uso: deploy/tests/prueba-compose.sh [oracle]     (HTTP_PORT, por defecto 18080)
#      E2E_ARGS="--project=capturas" CAPTURAS=1 deploy/tests/prueba-compose.sh   (capturas)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
export HTTP_PORT="${HTTP_PORT:-18080}" API_PORT="${API_PORT:-127.0.0.1:18000}"
export MAILPIT_PORT="${MAILPIT_PORT:-18025}"
files=(-f compose.yaml)
if [ "${1:-}" = "oracle" ]; then
    files+=(-f compose.oracle.yaml)
fi
# Directorio LDAP de ejemplo para las pruebas E2E de login con LDAP.
files+=(-f deploy/tests/compose.ldap.yaml)
# Clave maestra de secretos para las pruebas de conexiones.
files+=(-f deploy/tests/compose.e2e.yaml)
project="cm-prueba-$$"
base="http://localhost:$HTTP_PORT"

compose() { docker compose -p "$project" "${files[@]}" "$@"; }

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        compose logs --tail 50 >&2 || true
    fi
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    exit "$status"
}
trap cleanup EXIT

echo "==> Las variables CM_* del fichero .env llegan a los servicios del backend"
env_file="$(mktemp)"
printf 'CM_LDAP__USER_SEARCH_FILTER=(sAMAccountName={username})\n' > "$env_file"
config="$(CM_ENV_FILE="$env_file" compose config --format json)"
rm -f "$env_file"
for service in migrate api worker scheduler; do
    printf '%s' "$config" |
        python3 -c "import json, sys; e = json.load(sys.stdin)['services']['$service']['environment']; sys.exit(e.get('CM_LDAP__USER_SEARCH_FILTER') != '(sAMAccountName={username})')" ||
        { echo "FALLO: CM_LDAP__USER_SEARCH_FILTER no llega a $service" >&2; exit 1; }
done
echo "ok"

echo "==> Todos los servicios del backend montan los datasets y las CAs"
for service in migrate api worker scheduler; do
    printf '%s' "$config" |
        python3 -c "import json, sys; v = {m['target'] for m in json.load(sys.stdin)['services']['$service'].get('volumes', [])}; sys.exit(not {'/data/datasets', '/certs'} <= v)" ||
        { echo "FALLO: $service no monta /data/datasets y /certs" >&2; exit 1; }
done
echo "ok"

echo "==> Levantando el stack (${files[*]})"
compose up -d --build --wait --wait-timeout 600

echo "==> Comprobando endpoints"
curl -fsS "$base/health/ready" | grep -q '"status":"ok"'
curl -fsS "$base/api/v1/info" | grep -q '"name":"cuadro-mando"'
curl -fsS "$base/ruta/de/la/spa" | grep -q "<title>Cuadro de mando</title>"
echo "ok"

echo "==> migrate copia a la BBDD la configuración editable del entorno (la primera vez)"
compose logs migrate | grep "Configuración «llm» copiada del entorno" | grep -q CM_LLM__BASE_URL &&
    compose logs migrate | grep "Configuración «mail» copiada del entorno" | grep -q CM_MAIL__HOST ||
    { echo "FALLO: migrate no copia la configuración del entorno" >&2; exit 1; }
echo "ok"

echo "==> Diagnóstico (diag) contra el stack"
compose run --rm --no-deps -T api diag --only database storage secrets settings redis processes ldap llm ||
    { echo "FALLO: diag encuentra errores en el stack" >&2; exit 1; }

echo "==> Pruebas E2E contra $base"
# shellcheck disable=SC2086 # E2E_ARGS son argumentos de Playwright separados por espacios
(cd e2e && E2E_BASE_URL="$base" E2E_MAILPIT_URL="http://localhost:$MAILPIT_PORT" npm test -- ${E2E_ARGS:-})
