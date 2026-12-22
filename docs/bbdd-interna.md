# BBDD interna: reglas de portabilidad (PostgreSQL / Oracle ≥ 19c)

La BBDD interna guarda los metadatos de la aplicación: usuarios, conexiones, consultas, cuadros de mando,
auditoría… Debe funcionar igual en **PostgreSQL** y en **Oracle 19c o superior**. Estas reglas garantizan
que un modelo o una migración funcionan en ambos motores. Las pruebas de integración los verifican en los dos.

## Decisiones

- **SQLAlchemy 2 en modo síncrono.** Lo comparten la API, los workers y el scheduler. Los endpoints de
  FastAPI que acceden a BBDD se declaran con `def` y se ejecutan en el *threadpool*.
- **Modo de compatibilidad 19c.** En Oracle, `create_engine` limita la versión que ve el dialecto a 19c
  (`CM_DATABASE__ORACLE_COMPAT_VERSION`). Así, aunque el CI use Oracle Free 23ai, el DDL generado es el
  de 19c: sin `BOOLEAN` ni `JSON` nativos.
- **Migraciones únicas con Alembic** para ambos motores: no se escribe SQL específico de un motor.

## Reglas para modelos

| Regla | Motivo |
|---|---|
| Hereda de `cuadro_mando.db.base.Base` e importa el módulo en `db/models/__init__.py` | Convención de nombres y autogeneración |
| Identificadores (tablas, columnas, índices, restricciones) de **≤ 30 caracteres**, minúsculas, sin palabras reservadas | Oracle con `COMPATIBLE` < 12.2 limita a 30; evita comillas. Lo comprueba `tests/unit/db/test_naming.py` |
| No pongas nombre a índices y restricciones: la convención los genera y acorta con un hash | Nombres deterministas de ≤ 30 caracteres |
| Clave primaria: `IdMixin` (`BIGINT` identidad) | Columnas identidad en ambos (Oracle ≥ 12c) |
| `String(n)` siempre con longitud, `n` ≤ 4000 | `VARCHAR2` requiere longitud; se crea con semántica `CHAR` |
| `Text` para textos largos | `TEXT` / `CLOB` |
| Fechas: `UTCDateTime` (o `TimestampMixin`), siempre con zona horaria | Se guarda en UTC; en Oracle como `TIMESTAMP` |
| JSON: `PortableJSON` | `JSONB` / `CLOB`. No consultes dentro del JSON en SQL |
| `Boolean` normal | `BOOLEAN` / `SMALLINT` |
| Valores por defecto en Python (`default=`), no en BBDD (`server_default=`) | Evita funciones específicas de cada motor |
| No uses `''` con significado distinto de `NULL` | En Oracle la cadena vacía **es** `NULL` |
| Nada de tipos o funciones específicas (`ARRAY`, `JSONB` directo, `ILIKE`, secuencias manuales…) | Portabilidad |

## Migraciones

```bash
# Crear una revisión (con la BBDD apuntada por CM_DATABASE__URL en la versión actual)
uv run alembic revision --autogenerate -m "descripción"

# Aplicar / revertir / comprobar
uv run cuadro-mando-db upgrade
uv run cuadro-mando-db downgrade -1
uv run cuadro-mando-db check     # falla si hay cambios en los modelos sin migración
```

- Revisa siempre la migración generada; Alembic no detecta renombrados.
- Las pruebas `tests/integration/db/test_migraciones.py` ejecutan `upgrade → downgrade → upgrade` y
  `check` en PostgreSQL y Oracle (`make test-integration` y `make test-integration-oracle`).

## Configuración

| Variable | Por defecto | Descripción |
|---|---|---|
| `CM_DATABASE__URL` | `postgresql+psycopg://cuadro_mando:cuadro_mando@localhost:5432/cuadro_mando` | `oracle+oracledb://usuario:clave@host:1521/?service_name=SERVICIO` para Oracle |
| `CM_DATABASE__POOL_SIZE` | `5` | Conexiones del pool |
| `CM_DATABASE__MAX_OVERFLOW` | `10` | Conexiones extra temporales |
| `CM_DATABASE__POOL_RECYCLE_SECONDS` | `1800` | Reciclado de conexiones (cortafuegos que cierran conexiones inactivas) |
| `CM_DATABASE__ECHO` | `false` | Registra el SQL ejecutado |
| `CM_DATABASE__ORACLE_COMPAT_VERSION` | `[19]` | Versión de Oracle que emula el dialecto |

El driver de Oracle es `python-oracledb` en modo *thin*: no necesita Oracle Instant Client.

## Pruebas

- Fixtures `session` (transacción revertida al final) y `factories` en `tests/integration/db/conftest.py`.
- Factories en `tests/factories.py`: usa las funciones tipadas `crear_*`.
