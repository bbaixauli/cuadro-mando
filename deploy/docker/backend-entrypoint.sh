#!/bin/sh
# Punto de entrada del backend.
#
# CAs en tiempo de ejecución: si se monta una carpeta en /certs (o CM_EXTRA_CA_DIR) con certificados
# PEM (*.crt / *.pem), se combinan con las del sistema en un bundle propio y se exportan
# SSL_CERT_FILE / REQUESTS_CA_BUNDLE / CURL_CA_BUNDLE. Funciona sin root y con sistema de ficheros
# de solo lectura (usa /tmp).
#
# Órdenes: api (por defecto) | worker | scheduler | migrate | db <args de cuadro-mando-db> |
#          diag <args de cuadro-mando-diag> | <cualquier otro comando>
set -eu

ca_dir="${CM_EXTRA_CA_DIR:-/certs}"
extra=""
for f in "$ca_dir"/*.crt "$ca_dir"/*.pem; do
    [ -f "$f" ] && extra="$extra $f"
done
if [ -n "$extra" ]; then
    bundle="${TMPDIR:-/tmp}/ca-bundle.crt"
    # shellcheck disable=SC2086
    cat /etc/ssl/certs/ca-certificates.crt $extra > "$bundle"
    export SSL_CERT_FILE="$bundle" REQUESTS_CA_BUNDLE="$bundle" CURL_CA_BUNDLE="$bundle"
    echo "entrypoint: CAs adicionales cargadas desde $ca_dir:$extra" >&2
fi

cmd="${1:-api}"
[ $# -gt 0 ] && shift
case "$cmd" in
    api)
        if [ "${CM_MIGRATE_ON_START:-false}" = "true" ]; then
            cuadro-mando-db upgrade
        fi
        exec cuadro-mando-api "$@"
        ;;
    worker)
        exec cuadro-mando-worker "$@"
        ;;
    scheduler)
        exec cuadro-mando-scheduler "$@"
        ;;
    migrate)
        exec cuadro-mando-db upgrade "$@"
        ;;
    db)
        exec cuadro-mando-db "$@"
        ;;
    diag)
        exec cuadro-mando-diag "$@"
        ;;
    *)
        exec "$cmd" "$@"
        ;;
esac
