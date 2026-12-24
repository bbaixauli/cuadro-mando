# Guía de la API

Para integrar otras aplicaciones: descargar datos de consultas y tablas, y cargar tablas internas.
La interfaz web usa la misma API, que está en `/api/v1`.

## Autenticación con tokens

Las integraciones se autentican con un **token de API** en la cabecera `Authorization`:

```bash
export CM=https://cuadros.empresa.local
export TOKEN=cm_1a2b3c4d_...
curl -H "Authorization: Bearer $TOKEN" "$CM/api/v1/auth/whoami"
```

- Se crean en el menú de usuario → *Tokens de API* (ver el [manual de usuario](manual-usuario.md#tokens-de-api)).
  Para un sistema, mejor una **cuenta de servicio**, cuyos tokens crea un administrador (ver el
  [manual de administración](manual-administracion.md#tokens-de-api-y-cuentas-de-servicio)).
- **Ámbitos**: `read` para leer y descargar; `upload` para cargar tablas internas.
- El token actúa con los permisos de su usuario: necesita permiso de **descarga** sobre lo que lee
  y de **edición** sobre las tablas que carga, y se aplica su seguridad de datos.
- `GET /api/v1/auth/whoami` devuelve el usuario, sus permisos y los ámbitos del token: sirve para
  comprobar que funciona.
- Los tokens solo sirven para leer y cargar datos: la administración exige sesión web. Con token no
  hace falta la cabecera CSRF.
- Cada llamada queda en la auditoría (`api.call`).

## Descargar datos

Cada consulta y cada tabla interna tiene un **dataset**: su último resultado. Para encontrar su
identificador:

```bash
curl -H "Authorization: Bearer $TOKEN" "$CM/api/v1/datasets"          # los que puedes ver
curl -H "Authorization: Bearer $TOKEN" "$CM/api/v1/datasets/12"       # columnas y fecha de los datos
```

`GET /api/v1/datasets/{id}/data` descarga los datos, con filtros y agregaciones en la URL:

```bash
# CSV con todas las columnas
curl -H "Authorization: Bearer $TOKEN" -o ventas.csv "$CM/api/v1/datasets/12/data"

# JSON con dos columnas, filtrado y ordenado
curl -H "Authorization: Bearer $TOKEN" \
  "$CM/api/v1/datasets/12/data?format=json&columns=provincia,importe&filter=importe:ge:100&sort=-importe"

# Excel agrupado por provincia
curl -H "Authorization: Bearer $TOKEN" -o resumen.xlsx \
  "$CM/api/v1/datasets/12/data?format=xlsx&group_by=provincia&aggregate=sum:importe:total"
```

| Parámetro | Ejemplo |
| --- | --- |
| `format` | `csv` (por defecto), `json`, `xlsx` |
| `columns` | `provincia,importe` |
| `filter` (repetible) | `provincia:eq:Valencia`, `provincia:in:Valencia\|Alicante`, `fecha:between:2026-01-01\|2026-01-31`, `baja:is_null` |
| `group_by` y `aggregate` (repetibles) | `group_by=provincia&aggregate=sum:importe:total&aggregate=count::filas` |
| `sort` | `-importe,provincia` (`-`, descendente) |
| `limit` y `offset` | Paginación |
| `csv_delimiter` | `comma`, `semicolon`, `tab` |
| `snapshot_id` | Un resultado anterior de los que se conservan (sin él, el último) |

Operadores de `filter`: `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`, `not_in`, `between`, `contains`,
`starts_with`, `is_null` y `not_null`. Agregaciones: `count`, `count_distinct`, `sum`, `avg`, `min`
y `max`.

- La respuesta se envía en *streaming*, hasta `CM_DATASETS__EXPORT_MAX_ROWS` filas (1 000 000). Las
  cabeceras `X-Row-Count` y `X-Truncated` dicen cuántas filas van y si se ha cortado.
- CSV en UTF-8 con BOM (Excel lo abre bien); los decimales en JSON van como texto, para no perder
  precisión.
- Para consultas complejas, `POST` a la misma ruta con la consulta en JSON (la misma estructura que
  `POST /api/v1/datasets/{id}/query`, más `format` y `csv_delimiter`).

**Resultados anteriores**: si la consulta conserva resultados pasados (ver la [retención de
resultados](manual-administracion.md#retención-de-resultados)), `GET /api/v1/datasets/{id}/snapshots`
los lista, con su fecha (`started_at`), filas y por qué se conservan (`retention`). Para descargar
uno, pasa su `id` en `snapshot_id`:

```bash
curl -H "Authorization: Bearer $TOKEN" "$CM/api/v1/datasets/12/snapshots"
curl -H "Authorization: Bearer $TOKEN" -o cierre-noviembre.csv \
  "$CM/api/v1/datasets/12/data?snapshot_id=345"
```

Si el resultado ya no se conserva, la respuesta es 404.

**Desde Excel o Power BI**: *Obtener datos → Desde la web*, con la URL de `…/data?format=csv` y la
cabecera `Authorization: Bearer …` en las opciones avanzadas.

**Datasets combinados**: se descargan igual (`/datasets/{id}/data`, con el id del combinado),
siempre con los últimos datos de cada dataset que cruzan: no admiten `snapshot_id`. El token
necesita permiso sobre el combinado y sobre cada uno de sus datasets.

## Cargar tablas internas

Con un token con ámbito `upload` y permiso de edición sobre la tabla:

```bash
# La definición de la tabla (columnas, tipos y clave)
curl -H "Authorization: Bearer $TOKEN" "$CM/api/v1/tables/3"

# Filas en JSON: append (por defecto), upsert por la clave o replace (sustituye todas)
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "replace", "rows": [{"codigo": "V1", "nombre": "Valencia"}]}' \
  "$CM/api/v1/tables/3/load"

# Un fichero CSV, Excel o JSON (por defecto, upsert)
curl -X POST -H "Authorization: Bearer $TOKEN" \
  -F file=@provincias.csv -F mode=replace \
  "$CM/api/v1/tables/3/import"
```

- Cada fila se valida contra la definición de la tabla. Si alguna no es válida, no se carga nada y
  la respuesta (422) indica la fila (empezando en 1) y el problema.
- Las cargas son atómicas y, en una misma tabla, se aplican de una en una.
- Límites: `CM_TABLES__MAX_ROWS` filas por tabla (100 000) y `CM_TABLES__IMPORT_MAX_BYTES` por
  petición (20 MiB; si no, 413).

## Errores

Todos los errores tienen el mismo formato:

```json
{"error": {"code": "invalid_parameter", "message": "…", "detail": {…}, "request_id": "…"}}
```

| Código HTTP | Significado |
| --- | --- |
| 401 | Falta el token, no es válido, ha caducado o se ha revocado |
| 403 | El token no tiene el ámbito o el usuario no tiene el permiso (`code` lo precisa) |
| 404 | No existe o no tienes ningún permiso sobre ello |
| 413 | Petición demasiado grande |
| 422 | Datos no válidos; `detail` dice cuáles |
| 429 | Demasiadas peticiones; `Retry-After` indica cuándo reintentar |

El `request_id` (también en la cabecera `X-Request-ID`) identifica la petición en los logs del
servidor: inclúyelo al pedir ayuda.

## Referencia completa

- **OpenAPI**: `GET /api/v1/openapi.json`, con todas las rutas, sus parámetros y sus respuestas.
- **Documentación interactiva**: `/api/v1/docs`, fuera de producción (`CM_ENVIRONMENT` distinto de
  `production`).
- El cliente TypeScript de la interfaz se genera del OpenAPI con `make api-client` (ver
  [frontend/README.md](../frontend/README.md)).
