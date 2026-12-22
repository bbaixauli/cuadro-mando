#!/usr/bin/env bash
# Genera el cliente tipado de la API a partir del esquema OpenAPI del backend.
#   src/api/openapi.json  → esquema exportado por el backend (cuadro-mando-openapi)
#   src/api/schema.d.ts   → tipos para openapi-fetch (openapi-typescript)
# openapi-typescript necesita la API JS de TypeScript 5 (TypeScript 7 no la tiene), así que se
# ejecuta con npx y versiones fijadas, sin añadirlo a las dependencias del proyecto.
set -euo pipefail

cd "$(dirname "$0")/.."
(cd ../backend && uv run --frozen cuadro-mando-openapi) > src/api/openapi.json
npx --yes -p openapi-typescript@7.13.0 -p typescript@5.9.3 \
    openapi-typescript src/api/openapi.json -o src/api/schema.d.ts
npx prettier --write src/api/openapi.json src/api/schema.d.ts > /dev/null
