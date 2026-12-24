# Backend

API (FastAPI), workers y scheduler de la aplicación.

Este documento es la referencia **para desarrollar**: módulos, endpoints, decisiones de diseño y
pruebas. Cómo se usa, se administra y se despliega la aplicación está en los
[manuales](../docs/README.md), y las variables, en la
[referencia de configuración](../docs/configuracion.md).

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- Python 3.13 (uv lo instala si no está disponible)

## Uso

```bash
uv sync                    # instala dependencias (incluye grupo dev)
uv run ruff check .        # lint
uv run ruff format .       # formato
uv run mypy                # tipos
```

El código vive en `src/cuadro_mando/` y las pruebas en `tests/`.

## Ejecución

```bash
CM_ENVIRONMENT=development CM_LOG_FORMAT=console uv run cuadro-mando-api
# o con recarga automática:
uv run uvicorn --factory cuadro_mando.main:create_app --reload
```

| Ruta | Descripción |
|---|---|
| `/health/live` | El proceso responde |
| `/health/ready` | BBDD interna y Redis disponibles (503 si alguna falla) |
| `/api/v1/system/status` | Estado del sistema completo, por pasos (`connections.manage`); ver abajo |
| `/api/v1/…` | API pública versionada |
| `/api/v1/openapi.json` | Esquema OpenAPI |
| `/api/v1/docs` | Documentación interactiva (desactivada en producción) |

Convenciones de la API:

- Errores con formato común `{"error": {"code", "message", "detail", "request_id"}}`. Para errores de
  negocio lanza `AppError` o sus subclases (`NotFoundError`, `ConflictError`, `ForbiddenError`).
- Cada petición tiene un `X-Request-ID` (se respeta el recibido si es válido) que aparece en todos los logs.
- Endpoints que usan la BBDD interna: declarados con `def` (síncronos) y la dependencia `SessionDep`.

## Configuración

Variables de entorno con prefijo `CM_` (anidadas con `__`); también se lee un fichero `.env`. Todas
están en la [referencia de configuración](../docs/configuracion.md), que se genera desde
`config.py` (`make docs-config`): al añadir o cambiar un ajuste, ponle `description=` y regenérala.

### Configuración desde la administración

Las políticas y los límites se cambian sin reiniciar (`cuadro_mando/runtime_settings.py`, #98;
diseño en el [plan](../docs/plan-administracion.md)):

- **Qué es editable**: `EDITABLE` lista los campos de cada grupo (`auth`, `connections`,
  `datasets`, `tables`, `worker`, `audit`, `ldap`, `llm` y `mail`). Lo demás se queda en el entorno (en
  LDAP y LLM, `ca_file`: la CA en texto va en `ca_pem`, que se suma a la del fichero).
- **Secretos** (`SECRETS`: `ldap.bind_password`, `llm.api_key` y `mail.password`): en la fila van cifrados con la
  clave maestra (propósito `settings.<grupo>.<campo>`), la API nunca los devuelve (solo `is_set`) y
  la auditoría solo dice si cambian. Un `PUT` que no los incluye los conserva; con `null` se borran.
  Sin `CM_SECRETS__MASTER_KEY` no se pueden guardar, y la copia inicial deja en el entorno los
  grupos con secretos (con un aviso). `cuadro-mando-db rotate-secrets` también los vuelve a
  cifrar.
- **Almacenamiento**: una fila `settings.<grupo>` de `app_config` con los valores fijados. Sin fila,
  el grupo sale del entorno. Con fila, cada campo editable sale de ella o de su valor por defecto,
  y lo no editable sigue saliendo del entorno.
- **Copia inicial**: `cuadro-mando-db upgrade` crea la fila de cada grupo que no la tiene con las
  variables editables del entorno (`seed`) y lo audita como `settings.seed`. Los grupos sin
  ninguna variable no se copian (un `migrate` con otro entorno no fija valores por defecto). Las variables que
  sigan en el entorno con otro valor se ignoran y se avisa (`ignored_env`): en el log al arrancar,
  en *Estado del sistema* (apartado *Configuración*) y en `cuadro-mando-diag`.
- **Validación**: el grupo completo con el modelo de `config.py`, más zona horaria, cron, esperas
  de reintento y filas de la vista previa. No se guarda una combinación inválida.
- **En cada proceso**: `SettingsProvider` combina el entorno con las filas y guarda el resultado
  10 s. `SettingsDep` y `Jobs.settings` lo usan, así que la API, el worker y el planificador
  aplican los cambios sin reiniciar. Lo que se construye al arrancar se actualiza al cambiar:
  espera de los pools, caché de esquemas, opciones de reintento de cada mensaje y trabajos del
  planificador (purga de la auditoría y dataset de uso).
- **API** (`/api/v1/settings`, permiso `settings.manage`):
  - `GET`: cada grupo con el valor efectivo, el valor por defecto, el origen (`default`, `env` o
    `admin`), si se ignora la variable del entorno y el tipo y los límites de cada campo;
  - `PUT /{grupo}` con `values` (los que se fijan) y `reset` (los que vuelven al valor por defecto).
    Si algo no vale, 422 `invalid_settings` con los campos en `detail`;
  - `DELETE /{grupo}`: todo el grupo al valor por defecto (no al del entorno);
  - `POST /ldap/test` y `POST /llm/test`: las mismas comprobaciones que *Probar LDAP* y *Probar
    LLM*, con los valores que quedarían al aplicar `values` y `reset`, sin guardarlos;
  - `POST /mail/test`: DNS, TCP, TLS o STARTTLS, inicio de sesión SMTP y, con `to`, un correo de
    prueba, con los valores sin guardar (`deliveries/mail.py`, `diagnose_mail`). Se audita como
    `settings.test`;
  - `POST /llm/models`: los modelos que el servidor ofrece a la clave (`GET /v1/models`) con sus
    límites si es LiteLLM (`/model/info`), o `error` y `hint` si no se pueden obtener. La pantalla
    los muestra en un selector.
- **No dejarse fuera**: un usuario de LDAP no puede guardar una configuración LDAP con la que no
  podría volver a entrar (LDAP desactivado, o un grupo requerido del que no es miembro o con el que
  no se le encuentra; se comprueba con la cuenta de servicio): 422 `would_lock_out`, salvo con
  `force: true`.
- **LDAP al cambiar**: la API reconstruye el autenticador LDAP cuando cambia su configuración, así
  que el login usa los valores nuevos sin reiniciar.
- **Auditoría**: `settings.update` y `settings.reset` con el grupo y cada campo con su valor
  anterior y el nuevo.

## Autenticación

- Sesiones guardadas en la BBDD interna. La cookie `cm_session` (httpOnly, SameSite=Lax) lleva un
  token aleatorio, del que solo se guarda el hash SHA-256.
- Protección CSRF por doble envío: las peticiones que modifican datos deben llevar en la cabecera
  `X-CSRF-Token` el valor de la cookie `cm_csrf`, que también devuelven `/api/v1/auth/login` y `/me`.
- Contraseñas con Argon2id. Al cambiar la propia contraseña se cierran las demás sesiones; al
  restablecerla un administrador se cierran todas y el usuario debe cambiarla al entrar.
- Endpoints en `/api/v1/auth` (login, logout, me, password), `/api/v1/users` y `/api/v1/roles`.

## Tokens de API

Para integraciones (descargas y cargas de datos):

- Cada usuario crea los suyos (`/api/v1/tokens`). Las **cuentas de servicio** (usuarios sin
  contraseña ni sesiones, `POST /api/v1/users/service-accounts`) los reciben de un administrador con
  `users.manage`, que debe tener todos los permisos de la cuenta.
- Formato `cm_<prefijo>_<secreto>`, en la cabecera `Authorization: Bearer …`. Solo se guarda el hash
  SHA-256; el valor se muestra una vez al crearlo. Caducidad obligatoria (máximo
  `CM_AUTH__API_TOKEN_MAX_DAYS`), revocación y registro del último uso (fecha e IP).
- **Ámbitos**: `read` (descargas) y `upload` (cargas). El token actúa con los permisos de su usuario,
  limitados por los ámbitos, y deja de valer si el usuario se desactiva.
- Solo valen en los endpoints que los aceptan, declarados con `require_scope(TokenScope.READ)`; la
  administración exige sesión web. Con token no hace falta la cabecera CSRF.
- `GET /api/v1/auth/whoami` devuelve el usuario, los permisos y los ámbitos de la credencial, para
  comprobar un token.

## LDAP / Active Directory

Con `CM_LDAP__ENABLED=true`, quien no existe como usuario local se valida contra el directorio. Los
usuarios locales se validan siempre en local, aunque existan también en el directorio, así que el
administrador local sigue entrando si el directorio cae (en ese caso el login LDAP responde 503).

Las variables `CM_LDAP__*` y ejemplos para Active Directory y OpenLDAP están en la
[referencia de configuración](../docs/configuracion.md#ldap--active-directory).

- **Roles**: cada rol puede tener grupos LDAP (DN o nombre, sin distinguir mayúsculas). En cada
  acceso, los roles con grupos se conceden o quitan según la pertenencia; los roles sin grupos se
  asignan a mano y no se tocan.
- **Datos**: nombre, correo y atributos se copian del directorio en cada acceso (no se editan en la
  aplicación). Las contraseñas nunca se guardan.
- **Seguridad**: se rechazan contraseñas vacías (serían un bind anónimo), los nombres de usuario solo
  admiten `A-Z a-z 0-9 . _ @ -` y los valores se escapan en los filtros. Los intentos fallidos
  bloquean la cuenta igual que con los usuarios locales.
- **Probar LDAP** (Usuarios o Roles → «Probar LDAP», o `POST /api/v1/ldap/test` con
  `users.manage` o `roles.manage`): revisa por pasos la configuración (contraseñas sin cifrar, CA,
  grupos), cada servidor de `CM_LDAP__URLS` (DNS, TCP, TLS y rootDSE; si uno falla y otro responde,
  queda como aviso), la cuenta de servicio y las bases de búsqueda, que el filtro de usuarios
  encuentra entradas (con `*` como usuario) y que tienen los atributos de nombre, correo y
  adicionales, que el filtro de grupos encuentra grupos y que existen los grupos asignados a roles
  y el grupo requerido. Con un usuario, también su DN (si
  el filtro no lo encuentra, prueba `uid`, `sAMAccountName`, `userPrincipalName`, `cn` y `mail` y
  dice con cuál aparece), la contraseña si se indica (con los subcódigos de AD: 52e, 533, 775…),
  sus grupos, el grupo requerido y los roles que recibiría. No inicia sesión, no crea el usuario y no
  guarda la contraseña; queda auditado como `ldap.test`.
- **Diagnóstico de un login que falla**: eventos de log y causas en el
  [manual de administración](../docs/manual-administracion.md#un-usuario-del-dominio-no-puede-entrar).
- Librería: `ldap3`, Python puro (no necesita libldap en la imagen). No publica versiones desde
  2021, pero es estable y suficiente; `python-ldap` o `bonsai` son alternativas si hiciera falta.

## Autorización (roles y permisos)

Los permisos se conceden a **roles**, y los roles se asignan a usuarios. El superusuario tiene todos.
El catálogo está en `cuadro_mando/auth/permissions.py`:

- **Globales** (`Permission`): `users.manage`, `roles.manage`, `connections.manage`,
  `queries.create`, `dashboards.create`, `tables.manage`, `audit.view` y `appearance.manage`. `/api/v1/auth/me` devuelve
  los efectivos del usuario.
- **Por objeto** (`ObjectPermission` sobre un `ObjectType`): `view`, `edit`, `execute` y
  `download`. `edit` implica los demás; `execute` y `download` implican `view`.

Nadie concede lo que no tiene. Quien no es superusuario solo puede:

- dar a un rol permisos globales que él mismo tiene;
- modificar o borrar un rol si tiene todos sus permisos;
- asignar roles cuyos permisos tiene todos (quitarlos, siempre);
- conceder permisos sobre un objeto que él tiene sobre ese objeto.

Tampoco puede crear, modificar ni conceder el rol de superusuario.

Para proteger endpoints, en `cuadro_mando/auth/deps.py`:

```python
# Permiso global (o alguno de varios con any_of=True)
actor: Annotated[Principal, require(Permission.CONNECTIONS_MANAGE)]

# Permiso sobre el objeto cuyo id está en el parámetro de ruta: 404 sin ningún permiso
# (no se revela que existe), 403 con alguno pero no el pedido.
_: Annotated[Principal, require_object(ObjectType.QUERY, ObjectPermission.DOWNLOAD, "query_id")]
```

Para filtrar listados se usa `accessible_object_ids()`; al borrar un objeto, hay que borrar también
sus permisos con `delete_object_grants()` (no hay clave foránea, porque apuntan a tablas distintas),
que borra también los favoritos de todos los usuarios sobre él.

Los objetos con propietario (columna `owner_id`, registrados en `authz.OWNED_MODELS`) dan todos los
permisos a su propietario, y `require_object` responde 404 si el objeto no existe.

**Compartir**: quien puede editar un objeto decide qué roles lo ven, editan, ejecutan o descargan,
sin necesitar `roles.manage`. Lo hace con `GET /api/v1/sharing/{tipo}/{id}` y
`PUT /api/v1/sharing/{tipo}/{id}/roles/{rol}` (diálogo «Compartir» de la UI), siempre sin conceder
más de lo que tiene.

**Favoritos** (`cuadro_mando.favorites`, tabla `user_favorite`): cada usuario marca cuadros,
consultas, tablas internas y datos combinados (`dashboard`, `query`, `table` y `dataset`, este solo
de tipo `combined`) con `PUT` y `DELETE /api/v1/favorites/{tipo}/{id}` (204, idempotentes) y los
lista con `GET /api/v1/favorites`. Solo se puede marcar y solo se lista lo que el usuario puede ver
ahora (`visible_objects`, con las mismas reglas que los listados: un cuadro sin publicar, solo quien
lo edita); si pierde el acceso, la marca se conserva. No se audita.

**Página de inicio** (`cuadro_mando.home`): `GET /api/v1/me/home` devuelve en una llamada los
favoritos, los **usados recientemente** (los 8 últimos objetos distintos de la auditoría del
usuario en 90 días: `dashboard.view`, `query.run`, `query.preview` y `dataset.download`, que se
atribuye a la consulta, la tabla o el dato combinado del dataset), las **sugerencias** (si no hay
usados: los cuadros publicados más recientes), las **consultas planificadas que puede editar**
(última ejecución planificada, próxima, entregas de esa ejecución y cuántas han fallado en 7 días;
las que fallan, primero; 10 como mucho) y, con el permiso `system.status`, el **estado compacto**
(las comprobaciones de `/health/ready` y los latidos de workers y planificador).

Además, la **bienvenida** y los **destacados** que configura quien tiene `appearance.manage` con
`GET` y `PUT /api/v1/home-settings`: el texto (2.000 caracteres, sin HTML) y hasta 6 enlaces se
guardan en `app_config` (`home.welcome`), aparte de la apariencia pública; los destacados, en la
tabla `home_featured` (una fila por rol, o sin rol para todos; se borran con el rol y, con
`delete_object_grants`, con el objeto). Destacar no da permisos: `featured_for` filtra con
`visible_objects`, y la respuesta de administración avisa de los roles sin permiso
(`roles_without_access`) y de los cuadros sin publicar.

## Conexiones a fuentes de datos

Con el permiso `connections.manage` se gestionan **servidores** (motor PostgreSQL, Oracle o
MySQL/MariaDB, host, puerto, BBDD o servicio, TLS), **credenciales** (usuario y contraseña,
reutilizables en varios servidores) y **conexiones** (servidor + credencial + esquema por defecto).
Quien tiene `queries.create` ve las conexiones activas en `GET /api/v1/connections/available`.

- **Oracle**: se conecta por **nombre de servicio** (por defecto) o por **SID** (`use_sid`; en la
  interfaz, «Conectar por»). Si el listener responde `DPY-6001: Service … is not registered`, el
  valor es un SID: cambia a SID. Driver `python-oracledb` en modo *thin*: Oracle ≥ 12.1, sin
  cifrado nativo de Oracle (usa TCPS) ni verificadores de contraseña 10G.
- **TLS**: `disable`, `verify` (CA y nombre del servidor; CA propia en PEM o las del sistema) o
  `require` (cifrado sin verificar: solo para pruebas, se marca como inseguro y queda auditado).
- **Probar servidor**: `POST /api/v1/db-servers/{id}/test`, o `POST /api/v1/db-servers/test` con
  los datos del formulario sin guardar. No necesita credencial: comprueba por pasos que el host se
  resuelve, que el puerto acepta conexiones, que quien responde es **el motor elegido** (y no otro
  servicio o motor) y el TLS (certificado, CA, caducidad, nombre). En Oracle comprueba además que el
  servicio o SID existe y, si no, si el valor sirve con la otra opción de «Conectar por». Para eso
  hace un intento de login con el usuario inexistente `cm_diagnostico`, que puede aparecer en el
  registro de auditoría de la BBDD de origen.
- **Probar conexión**: `POST /api/v1/connections/{id}/test`, o `POST /api/v1/connections/test` con
  servidor y credencial sin guardar. Repite los pasos del servidor y añade autenticación, esquema
  por defecto y lectura del catálogo (tablas visibles). Responde 200 con `ok`, la versión, el error,
  una **pista** (causa probable y qué revisar) y los pasos (`steps`: `key`, `status` `ok` /
  `warning` / `failed` / `skipped`, `message`, `hint`, `code`). Tiempo máximo:
  `CM_CONNECTIONS__TEST_TIMEOUT_SECONDS` (10 s).
- **Errores reconocidos**: `diagnostics/catalog.py` traduce los errores habituales de cada motor
  (ORA-01017, ORA-28000, DPY-6001/6003, `pg_hba.conf`, 28P01, MySQL 1045/1130…), de red y de TLS a
  una causa y una pista en castellano. Un host `localhost` o `127.0.0.1` es el propio contenedor de
  la aplicación, no el equipo anfitrión: se avisa en el paso DNS.
- No se borra un servidor ni una credencial que use alguna conexión (409 `in_use`).

### Conectores, límites y pools

`cuadro_mando.connectors` abre conexiones DB-API (psycopg 3, oracledb *thin* sin Instant Client,
PyMySQL) y `connectors.query.execute()` ejecuta consultas leyendo **por lotes** (cursor de servidor
en PostgreSQL, `SSCursor` en MySQL, `arraysize` en Oracle) a `pyarrow.RecordBatch`, sin cargar el
resultado entero en memoria. Las sesiones son de solo lectura en PostgreSQL y MySQL; en Oracle
conviene un usuario con permisos solo de lectura.

Tipos homogéneos en Arrow (detalle en `connectors/types.py`):

| Origen | Arrow |
|---|---|
| Enteros, `NUMBER(p,0)` con p ≤ 18 | `int64` |
| Reales, `NUMBER` / `numeric` sin precisión | `float64` |
| `DECIMAL(p,s)`, `NUMBER(p,s)`, `numeric(p,s)` | `decimal128(p,s)` (`decimal256` si p > 38) |
| Fecha | `date32` (el `DATE` de Oracle lleva hora: `timestamp`) |
| Fecha y hora / con zona | `timestamp[us]` / `timestamp[us, UTC]` |
| Texto, CLOB, JSON, UUID… | `string` |
| BLOB, RAW, bytea | `binary` |

Los límites por defecto de la instalación (consultas simultáneas, tiempos, filas…) son las
variables [`CM_CONNECTIONS__*`](../docs/configuracion.md#conexiones-a-las-fuentes-de-datos); cada
conexión puede fijar los suyos en la UI.

`connections.pool_for()` da el pool de una conexión (se sustituye si cambian sus parámetros y se
descarta al modificarla) y `connections.query_limits()`, sus límites.

### Fuentes REST

Un servicio REST es un servidor más con `engine: "rest"` (`cuadro_mando/connectors/rest.py`). Así
sus consultas tienen versiones, planificación, snapshots, seguridad de datos y todo lo demás.

- **Servidor**:
  - `base_url` (http o https; las credenciales nunca van en la URL). El host, el puerto y el modo
    TLS salen de ella; con https se verifica el certificado, con la CA propia en `ca_cert` si la
    hay, o no se verifica con `tls_mode: "require"`.
  - `rest`:
    - `auth`: `none`, `basic`, `bearer`, `api_key` (`api_key_name` y `api_key_in`: `header` o
      `query`) u `oauth2` (*client credentials*: `token_url` y `scope`);
    - `headers`: cabeceras fijas;
    - `proxy`: proxy propio de la fuente (sin él, `HTTPS_PROXY`/`NO_PROXY` del entorno);
    - `check_path`: ruta que se pide al probar la fuente.
- **Credencial de la conexión**:
  - el usuario es el de `basic` o el client_id de `oauth2`; con `bearer` y `api_key` basta un nombre
    descriptivo;
  - la contraseña es el secreto: contraseña, token, clave o client_secret;
  - una fuente sin autenticación puede no tener credencial (`credential_id: null`); en las demás
    falta da 409 `credential_required`.
- **Consulta**: el texto de la consulta es la **petición en JSON** (`RestRequest`). Una clave
  desconocida es un error.

  ```json
  {
    "method": "GET",
    "path": "ventas/{anio}",
    "query": {"desde": "{desde}"},
    "headers": {},
    "format": "json",
    "records_path": "data.items",
    "pagination": {"type": "page", "page_param": "page", "size_param": "size", "page_size": 100},
    "columns": [{"name": "importe", "path": "importe", "type": "number"}]
  }
  ```

  - Los parámetros se escriben `{nombre}`, en la ruta, la URL, las cabeceras y el cuerpo (POST).
    Un texto que es solo `{nombre}` conserva el tipo del valor.
  - Formato `json`, `csv` (`csv_delimiter`) o `xlsx` (`sheet`).
  - Sin `columns`, cada clave es una columna: los objetos se aplanan (`cliente_nombre`) y las
    listas quedan como texto JSON. Los tipos se deducen (entero, número, sí/no; el resto, texto)
    salvo los declarados (`string`, `integer`, `number`, `boolean`, `date`, `datetime`).
  - Paginación `page`, `offset` (`limit_param`), `cursor` (`cursor_path`), `next_url`
    (`next_url_path`) o `link_header`. Se para cuando no hay más, al llegar al límite de filas
    de la conexión o a `max_pages` (100; entonces el resultado se marca como cortado).
  - Solo se siguen URL del mismo servidor que la URL base, para no mandar las credenciales a
    otro sitio.
- La vista previa y los snapshots montan el resultado en memoria (acotado por el límite de filas).
  El explorador de esquemas y el asistente de SQL no aplican (422 `rest_source`). Los errores de
  la fuente responden 502 «Error de la fuente REST: …», con el código HTTP y una pista.
- Prueba del servidor (sin credencial: un 401 es un aviso) y de la conexión, con el token OAuth2
  como primer paso (`cuadro_mando/diagnostics/rest.py`).

### Explorador de esquemas

`GET /api/v1/connections/{id}/schemas` y `…/schemas/{esquema}/tables` devuelven los esquemas y las
tablas, vistas y columnas que la credencial puede leer (sin esquemas del sistema), para el editor
SQL y el asistente. Lo usan quienes tienen `queries.create` o `connections.manage`. Se guardan en
Redis durante `CM_CONNECTIONS__SCHEMA_CACHE_SECONDS` (3600). La clave incluye la huella de los
parámetros, así que cambiar el servidor o la credencial no sirve datos antiguos. Con
`?refresh=true` se vuelven a leer de la fuente. Si la fuente falla, la respuesta es 502
`source_error`; si la conexión está desactivada, 409 `connection_inactive`.

## Consultas

Una consulta es SQL de **solo lectura** sobre una conexión, con parámetros y metadatos de columnas.
La crea quien tiene `queries.create`, que pasa a ser su propietario, y se comparte con roles por
objeto.

- **Validación** (`cuadro_mando/queries/sql.py`, con `sqlglot` en el dialecto del motor): una
  única sentencia `SELECT`, `WITH … SELECT` o `UNION`/`INTERSECT`/`EXCEPT`. Se rechazan DML
  (también dentro de un `WITH`), DDL, `SELECT … INTO`, `FOR UPDATE` y lo que `sqlglot` no
  entiende (`CALL`, PL/SQL…). `POST /api/v1/queries/validate` informa de errores con su posición y
  de parámetros sin declarar o sin usar. Es una primera barrera: las sesiones son además de solo
  lectura en PostgreSQL y MySQL. **En Oracle usa una credencial con permisos solo de lectura**:
  allí no hay sesiones de solo lectura, y las transacciones `READ ONLY` fallan (ORA-01466) tras
  recargar tablas.
- **Parámetros** `:nombre` con tipo (`string`, `integer`, `number`, `date`, `datetime`,
  `boolean`), obligatorio o no, valor por defecto y lista fija de valores permitidos. Siempre se
  **enlazan**, nunca se concatenan. Al ejecutar se convierten a los marcadores del driver sin tocar
  el resto del texto. En PostgreSQL, un parámetro que solo se compara con `NULL` necesita su tipo:
  `CAST(:p AS text) IS NULL`.
- **Columnas**: tipo lógico (de Arrow), etiqueta y formato de presentación (`number:2`,
  `percent:1`, `currency:EUR`, `date`…). La UI las toma de la vista previa.
- **Vista previa** (`POST /api/v1/queries/preview`): ejecuta contra la fuente leyendo como mucho
  `limit` filas (`CM_CONNECTIONS__PREVIEW_ROWS` = 100, máximo `…PREVIEW_MAX_ROWS` = 1000), con un
  tiempo máximo de `CM_CONNECTIONS__PREVIEW_TIMEOUT_SECONDS` (30 s). En MySQL el corte se hace en
  el servidor (`sql_select_limit`). Exige `queries.create`, o `edit` sobre la consulta, y entonces
  solo contra su conexión. Se audita (`query.preview`), también cuando falla. Las cifras decimales
  viajan como texto para no perder precisión.
- **Versiones** (`cuadro_mando/queries/versions.py`): crear la consulta guarda la versión 1, y
  cada `PATCH` que cambia nombre, descripción, conexión, SQL, parámetros o columnas guarda otra
  (`saved_query_version`, copia completa; `saved_query.version` es la actual). Cambiar solo la
  ejecución bajo demanda no crea versión. `GET /queries/{id}/versions` las lista con los campos que
  cambian respecto a la anterior, `GET …/versions/{n}` da una completa y `POST
  …/versions/{n}/restore` (permiso `edit`) crea una versión nueva con su definición, validando de
  nuevo el SQL y los parámetros. Si la conexión de esa versión ya no existe responde 409
  `connection_missing` (las versiones guardan la conexión por id y nombre, sin clave ajena, para
  no impedir borrarla). Se audita como `query.restore`. Cada snapshot guarda la versión con que se
  obtuvo (`query_version`).
- No se borra una conexión que use alguna consulta (409 `in_use`). Al borrar una consulta se
  borran sus permisos y sus versiones.

## Datasets

Un **dataset** son datos materializados que consumen cuadros de mando, descargas y la API, sin
volver a la fuente. Hay uno por consulta (sus snapshots), uno por tabla interna y los del sistema
(el del cuadro de uso), además de los **combinados**. Un dataset tiene los permisos de su consulta o
tabla; los combinados, los suyos propios (`ObjectType.DATASET`, con propietario).

- **Snapshots** (`cuadro_mando/datasets/snapshots.py`, `materialize()`):
  - ejecutan la consulta y escriben el resultado en **Parquet** (zstd) lote a lote, sin cargarlo
    entero en memoria;
  - se escriben en una ruta temporal y se mueven al terminar, de modo que nunca se lee un fichero
    a medias;
  - guardan filas, tamaño, duración, si se cortó por el límite, el hash SHA-256 del SQL con los
    valores de los parámetros, quién o qué lo lanzó y, si falla, el error;
  - si un snapshot falla, el dataset sigue sirviendo el último correcto;
  - retención Abuelo-Padre-Hijo (`cuadro_mando/datasets/retention.py`): los
    `CM_DATASETS__KEEP_SNAPSHOTS` (3) últimos correctos y el último de cada uno de los
    `…RETENTION_DAILY` días, `…RETENTION_WEEKLY` semanas ISO y `…RETENTION_MONTHLY` meses más
    recientes con snapshots (por defecto 0: solo los últimos). Los periodos se calculan en la zona
    de la planificación (o `CM_WORKER__TIMEZONE`). Cada consulta puede tener la suya
    (`saved_query.retention`, en `PATCH /queries/{id}` con `retention`; `null` vuelve a la
    general), que se aplica al guardarla. `SnapshotOut.retention` dice por qué se conserva cada
    snapshot. Las tablas internas y el dataset de auditoría guardan solo los 2 últimos;
  - los nombres de columna repetidos se renombran (`id`, `id_2`).
- **Almacenamiento** (`CM_STORAGE__*`, ver la [referencia](../docs/configuracion.md#almacenamiento-de-los-datasets)):
  - directorio local (`CM_STORAGE__PATH`, en Docker el volumen `datasets-data`) o S3 compatible
    (MinIO, Ceph, SeaweedFS…), con endpoint, CA propia (`S3_CA_FILE`) y proxy (`S3_PROXY`);
  - se usa el sistema de ficheros de pyarrow: DuckDB no necesita su extensión `httpfs`, que se
    descarga de Internet.
- **Consultas** (`POST /api/v1/datasets/{id}/query`, `cuadro_mando/datasets/query.py`):
  - filtros (`eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`, `not_in`, `between`, `contains`,
    `starts_with`, `is_null`, `not_null`), agrupación, agregaciones (`count`, `count_distinct`,
    `sum`, `avg`, `min`, `max`), orden, paginación y total;
  - el SQL de DuckDB lo **construye el servidor**: las columnas se comprueban contra el esquema y
    se citan, y los valores van enlazados con `CAST` al tipo de la columna;
  - DuckDB se abre sin acceso a ficheros ni red, con memoria y hilos limitados
    (`CM_DATASETS__DUCKDB_MEMORY_LIMIT`, `…_THREADS`), y como mucho devuelve
    `CM_DATASETS__QUERY_MAX_ROWS` filas;
  - la seguridad de datos entra como `DataPolicy` (filtros obligatorios y columnas por las que se
    permite agrupar), ver [Seguridad de datos](#seguridad-de-datos).
- `GET /api/v1/datasets`, `/datasets/{id}` (columnas con la etiqueta y el formato de la consulta)
  y `/datasets/{id}/snapshots`.
- **Snapshots históricos**: `POST /datasets/{id}/query`, `POST /datasets/{id}/export` y `GET`/`POST
  /datasets/{id}/data` aceptan `?snapshot_id=` para leer un snapshot anterior de los que se
  conservan, con la misma seguridad de datos. Debe ser del dataset, correcto y con fichero; si no,
  404. Las columnas (y sus etiquetas) son las de ese snapshot. Los cuadros de mando y el análisis
  con el LLM usan siempre el actual.
- Al borrar una consulta se borran su dataset, sus snapshots y sus ficheros.
- **Datasets combinados** (`cuadro_mando/datasets/combined.py`): cruzan de 2 a 6 datasets de
  consultas o tablas internas (`dataset.definition`: componentes con alias, `inner`/`left` join por
  igualdad de columnas con los componentes anteriores y las columnas del resultado con su nombre).
  - No se materializan: DuckDB hace el cruce al consultar sobre el **último snapshot** de cada
    componente; no admiten `snapshot_id` (422 `combined_snapshot`).
  - La seguridad de fila de cada componente se aplica en una subconsulta **antes** del cruce, con
    la del usuario que lee. Si algún componente exige agregación, el resultado también, agrupando
    solo por las columnas que ese componente permite; el tamaño mínimo de grupo es el mayor.
  - Leerlo o descargarlo exige el permiso sobre el combinado y sobre cada componente (403 que
    nombra el que falta); el listado oculta los combinados con algún componente no visible.
  - `POST /datasets/preview` (prueba una definición sin guardarla), `POST /datasets` (exige
    `queries.create` y ver cada componente; el creador es el propietario), `PUT`/`DELETE
    /datasets/{id}` (solo combinados, con permiso de edición). Auditoría `dataset.create`,
    `dataset.update` y `dataset.delete`.
  - No se puede borrar una consulta o tabla cuyo dataset use un combinado (409 `in_use`); si un
    componente desaparece, leer el combinado da 409 `component_missing`.
  - Las descargas en segundo plano guardan la definición y la política de cada componente en el
    momento de pedirla. El análisis con el LLM no los admite.

## Tablas internas

Datos mantenidos desde la aplicación (catálogos, mapeos usuario→valores, festivos…), en
`/api/v1/tables` y en la pantalla *Tablas* (`cuadro_mando/tables/`):

- **Definición**: columnas con nombre, tipo (`string`, `integer`, `number`, `boolean`, `date`,
  `datetime`), etiqueta y si son obligatorias, y una **clave** de 1 a 5 columnas (obligatorias y
  sin repetidos). Al redefinir, las filas se convierten; si alguna no encaja, no se cambia nada y
  `detail.errors` indica cuáles.
- **Filas**: alta, modificación y borrado (`/tables/{id}/rows`), con validación por tipo y clave.
  La conversión acepta formatos habituales en castellano (`1,5`, `1.234`, `31/12/2026`, `sí`).
- **Importación** (`POST /tables/{id}/import`, multipart con `file` y `mode`): CSV (separador
  detectado, UTF-8 o Windows-1252) o Excel; la cabecera son los nombres o las etiquetas. Modos
  `upsert` (por defecto), `append` y `replace`. Todo o nada: con algún error no se importa nada y
  se devuelve la línea y el problema de cada fila.
- **Carga por API** (sistemas externos): `POST /tables/{id}/load` con `{"mode": …, "rows":
  [{…}, …]}` (por defecto `append`) o `POST /tables/{id}/import` con un fichero CSV, Excel o JSON.
  Aceptan **tokens de API con ámbito `upload`** (y permiso `edit` sobre la tabla); la definición
  se consulta con `GET /tables/{id}` (ámbito `read` o `upload`). La definición de la tabla es el
  esquema declarado: cada fila se valida contra ella y los errores se devuelven por fila
  (posición en `rows`, empezando en 1). Las cargas son atómicas y, en una misma tabla, se aplican
  de una en una (bloqueo de la fila de la tabla), así que cada snapshot ve un estado completo.
  Un cuerpo mayor que `CM_TABLES__IMPORT_MAX_BYTES` da 413.

  ```bash
  curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d '{"mode": "replace", "rows": [{"codigo": "V1", "nombre": "Valencia"}]}' \
    https://cuadro.example/api/v1/tables/3/load
  ```
- **Dataset**: cada cambio publica un snapshot Parquet de la tabla (`dataset_id`), que se consulta,
  descarga y protege con la seguridad de datos como cualquier otro.
- **Permisos**: crear exige `tables.manage`; después, permisos por tabla (`ObjectType.TABLE`,
  compartir en `/sharing/table/{id}`): `view` para leer, `edit` para cambiar filas y definición,
  `download` para descargar. El propietario los tiene todos.
- **Listas de valores de parámetros**: un parámetro de consulta puede tomar sus valores permitidos
  de una tabla (`choices_from`: tabla, columna de valor y de etiqueta). Al leer la consulta,
  `choices` trae los valores actuales de la tabla.
- Límites: `CM_TABLES__MAX_ROWS` (100.000 filas) y `CM_TABLES__IMPORT_MAX_BYTES` (20 MiB). Se
  auditan `table.create`, `table.update`, `table.delete`, `table.rows` y `table.import`.

## Cuadros de mando

Componentes sobre datasets colocados en una rejilla, con filtros globales, en `/api/v1/dashboards`
y en la pantalla *Cuadros de mando* (`cuadro_mando/dashboards/`).

- **Especificación** (`spec`, JSON versionado; esquema en `GET /dashboards/schema`): rejilla de 12
  columnas (`row_height` en píxeles) con hasta 60 componentes y 20 filtros. Se rechazan campos
  desconocidos.
  - Componentes: `kpi`, `line`, `bar`, `area`, `pie`, `table`, `pivot` y `text` (Markdown). Cada
    uno con `position {x, y, w, h}`, `options` de presentación y, salvo `text`, `data`: dataset,
    `dimensions`, `measures` (`func`, `column`, `label`, `format`), o `columns` sueltas en tablas,
    filtros fijos, orden y límite. Las medidas se devuelven como `m0`, `m1`…
  - Filtros globales: `date_range`, `values` y `number_range`, con `targets` (componente y columna)
    y valor inicial (`default`). Las fechas admiten `{from, to}` o atajos (`{"preset":
    "this_month"}`, `last_month`, `this_quarter`, `this_year`, `last_year`, `today`,
    `yesterday`, `this_week`, `{"preset": "last_n_days", "n": 30}`), que se calculan con la zona
    horaria `CM_WORKER__TIMEZONE`. Las opciones de un filtro de valores salen de una columna de un
    dataset o de una tabla interna (`source`).
- **Visualización** (frontend, `src/charts/`, con ECharts y TanStack Table): cada tipo usa los
  datos así:
  - `kpi`: valor de la primera medida; con una dimensión, el último punto frente al anterior y
    una línea de tendencia (`options.up_is_good: false` si subir es malo).
  - `line`, `bar` y `area`: la primera dimensión en el eje; la segunda, si la hay, da las series.
    Opciones `stacked` y `horizontal`.
  - `pie`: hasta seis porciones con nombre y el resto en «Otros»; `donut` para anillo.
  - `pivot`: filas por las primeras dimensiones y columnas por la última, con totales si las
    medidas se pueden sumar.
  - `table`: ordenable por columna.
  - `text`: Markdown sin HTML incrustado.

  Formatos en castellano (`es-ES`); las fechas mensuales se muestran como «ene 2026». Cada serie
  conserva su color en todo el cuadro, sobre una paleta de ocho posiciones validada para
  daltonismo en modo claro y oscuro; pasadas ocho series, el resto se agrupa en «Otros». Los
  gráficos se pueden ver como tabla.
- **Editor** (`/cuadros/{id}/editar`, para quien puede editar):
  - Rejilla de 12 columnas (react-grid-layout): los componentes se arrastran por su asa y se redimensionan por la esquina.
  - Panel lateral del componente seleccionado: tipo, título, dataset, dimensiones, medidas (cálculo, columna, etiqueta, formato), orden, límite y opciones.
  - Vista previa en vivo con `POST /dashboards/preview`, sin guardar.
  - Deshacer y rehacer (Ctrl+Z, Ctrl+Mayús+Z); escribir en un campo cuenta como un solo paso.
  - Guardar (Ctrl+S) con la revisión leída: ante un conflicto, se recarga la versión guardada o se sobrescribe con la propia.
  - Los componentes sin terminar se marcan y no dejan guardar; se avisa al salir con cambios sin guardar.
  - Botón *Filtros*: añadir, configurar y quitar filtros globales (nombre, tipo, origen de los valores, columna de cada componente y valor inicial). Al crear un periodo o elegir el origen de una lista, se enlaza solo con los componentes que tienen una columna evidente (la única fecha, o la del mismo nombre). La barra de filtros del editor sirve para probarlos en la vista previa.
- **Filtros en el visor**: barra encima de los componentes con un control por filtro: periodo
  (todas las fechas, atajos con el intervalo que abarcan, o desde/hasta), lista de valores con
  búsqueda y selección múltiple, y rango numérico (mínimo y máximo, al salir del campo o con
  Intro). Parten del valor inicial y *Restablecer* vuelve a él. Cada componente recibe solo los
  valores de los filtros que le afectan, así que cambiar uno no repite las consultas del resto.
- **Visor** (`/cuadros/{id}`):
  - Los valores de los filtros que difieren del inicial van en la URL (`?f.<filtro>=<JSON>`), así que el enlace muestra lo mismo a quien lo abre; los valores manipulados se ignoran.
  - Fecha de los datos (la del snapshot de los datasets, o el intervalo si son de momentos distintos).
  - *Actualizar* vuelve a pedir los datos y la actualización automática (1, 5, 15 o 60 minutos) queda en la URL (`?actualizar=5`), para pantallas murales.
  - Pantalla completa con la barra de filtros.
  - Menú de descarga en cada componente si se tiene permiso `download` sobre su dataset.
- **Descarga de un componente**: `POST /dashboards/{id}/components/{cid}/export` con
  `{"values", "format": "csv"|"xlsx"|"json", "csv_delimiter"}` devuelve los mismos datos que
  `/data` (filtros, seguridad de datos y límite del componente) con las etiquetas y formatos de las
  columnas. Exige `download` sobre el dataset y se audita como `dashboard.export`.
- **Opciones de los filtros de valores**: `GET /dashboards/{id}/filters/{fid}/values?q=&draft=`
  (y `POST /dashboards/filter-values` con `{source, q}` para el editor) devuelve hasta 500
  valores distintos que contienen `q`, con su etiqueta si salen de una tabla interna y
  `truncated` si hay más. Sobre un dataset se aplica la seguridad de datos de quien pregunta: solo
  ve los valores de sus filas.
- **Borrador y publicación**: `PUT /dashboards/{id}` guarda el borrador y exige la `revision`
  leída: si alguien ha guardado después, responde 409 `revision_conflict`. `POST
  /{id}/publish` y `/unpublish`. Quien solo puede ver el cuadro ve la última versión publicada; sin
  publicar, no lo ve. Quien edita pide el borrador con `?draft=true`.
- **Datos**: `POST /dashboards/{id}/components/{cid}/data` con `{"values": {filtro: valor}}`
  devuelve las columnas (etiqueta y formato) y las filas del componente. `POST /dashboards/preview`
  hace lo mismo con un componente sin guardar. Se aplican los filtros del componente, los globales
  y la **seguridad de datos** del usuario, que además necesita `view` sobre cada dataset: sin él
  ve el cuadro, pero no esos datos.
- **Permisos**: crear y duplicar exige `dashboards.create`. Después, permisos por cuadro
  (`ObjectType.DASHBOARD`, compartir en `/sharing/dashboard/{id}`): `view` para verlo y `edit`
  para el borrador, publicar, compartir y borrar. Al guardar o publicar se comprueba que el autor
  puede ver todos los datasets y tablas que usa (422 `invalid_spec`). Duplicar (`POST
  /{id}/duplicate`) copia lo que se ve: el borrador si se edita el original; si no, la versión
  publicada.
- Se auditan `dashboard.create`, `dashboard.update`, `dashboard.publish`, `dashboard.unpublish`,
  `dashboard.delete`, `dashboard.view` (ver la versión publicada) y `dashboard.export`.

## Seguridad de datos

### Reglas de fila

Con la seguridad de fila activa en un dataset (`PUT /api/v1/datasets/{id}/security`, permiso
`edit`; pestaña «Seguridad» de la consulta), cada usuario ve solo las filas que le corresponden
(`cuadro_mando/datasets/security.py`):

- Cada regla es `columna IN (valores)`, de un rol o de todos los usuarios. Los valores salen de un
  **atributo del usuario** (`username`, `email`, `display_name`, atributos LDAP o los atributos de
  los usuarios locales), de una **lista fija** o de una **tabla interna de mapeo**: los valores de
  `table_value_column` en las filas cuya `table_match_column` es (sin distinguir mayúsculas) el
  atributo `attribute` del usuario, `username` por defecto. La tabla de mapeo no se puede borrar
  ni perder esas columnas mientras la use una regla (409 `table_in_use`).
- Un usuario ve las filas que cumplen **todas** las reglas de **alguno** de sus grupos (cada uno
  de sus roles y el grupo «todos»). Con varios roles, ve la unión.
- **Deny by default**: sin ninguna regla que le aplique, no ve ninguna fila. Tampoco ve nada de un
  grupo si una regla de atributo o de tabla no tiene valores para él.
- Exentos: los superusuarios, quien edita la consulta (ya ve la fuente en la vista previa) y los
  roles exentos del dataset.
- Se aplica en el servidor, en todas las vías: consultas del visor y de la API, descargas y
  exportaciones asíncronas (guardan la política del usuario al pedirse). Se compone con el resto de
  filtros como un `WHERE` más, con los valores enlazados.
- Los cambios se auditan como `dataset.security`.

### Reglas de agregación

En la misma configuración (`aggregation_rules`), por rol o para todos: quien está sujeto a alguna
solo puede consultar **datos agregados**.

- Debe agrupar o agregar. Solo puede agrupar **y filtrar** por las columnas permitidas: filtrar por
  otras permitiría aislar filas. Si no, 403 `data_policy`.
- Con `min_group_size`, se omiten los grupos con menos filas (`HAVING count(*) >= n`).
- Con varias reglas (varios roles) se aplica lo más permisivo: la unión de columnas y el menor
  mínimo (ninguno si alguna regla no lo tiene).
- Tiene las mismas exenciones que las reglas de fila y no depende de `row_security`. Se aplica
  igual en consultas, descargas y API.
- `GET /api/v1/datasets/{id}` incluye `policy`: lo que se aplica al usuario actual, para que la UI
  se adapte.

### Ver como usuario

Un administrador (`users.manage`) puede comprobar qué ve otro usuario: en *Usuarios* →
*Ver como este usuario*. Se hace con `POST /api/v1/auth/view-as` `{user_id}`, que se audita como
`security.view_as` y devuelve el usuario y sus permisos. Después, las peticiones con la cabecera
`X-View-As: <id>` se evalúan con los permisos, roles y seguridad de datos de ese usuario.

- Es **de solo lectura**: solo se admiten GET/HEAD/OPTIONS y las consultas a datasets
  (`POST /datasets/{id}/query`). Cualquier otra petición (incluidas las descargas) da 403
  `view_as_read_only`.
- Solo un superusuario puede ver como otro superusuario. El usuario debe estar activo.
- Solo funciona con la sesión web, no con tokens de API. La UI muestra un aviso permanente con la
  opción de salir.

## Descargas

`POST /api/v1/datasets/{id}/export` (permiso `download`) exporta el resultado de una consulta
sobre el último snapshot: los mismos filtros, agrupación y orden que `…/query`, sin paginar y hasta
`CM_DATASETS__EXPORT_MAX_ROWS` filas (`cuadro_mando/datasets/export.py` y `exporting.py`).

- **CSV** (separador `,`, `;` o tabulador, UTF-8 con BOM para Excel) y **JSON** (lista de
  objetos; los decimales, como texto) se generan lote a lote desde DuckDB y se envían en
  *streaming*.
- **Excel**: xlsxwriter en modo `constant_memory`, con tipos reales (números, fechas, booleanos),
  la etiqueta de cada columna como cabecera y su formato (`number:2` → `#,##0.00`,
  `currency:EUR`, `percent:1`, `date`…), cabecera fija y autofiltro. Se corta en el máximo de
  filas de una hoja.
- En CSV, los textos que empiezan por `=`, `+`, `-` o `@` llevan delante `'` para que la hoja de
  cálculo no los ejecute (*CSV injection*).
- **Exportaciones grandes**: por encima de `CM_DATASETS__EXPORT_SYNC_MAX_ROWS` filas la respuesta
  es 202. Un worker prepara el fichero en el almacenamiento (`exports/`) y el usuario lo descarga
  desde `GET /api/v1/exports/{id}/file`. La UI avisa cuando está lista y lo lista en «Mis
  exportaciones». Caducan a las `CM_DATASETS__EXPORT_TTL_HOURS` horas. Al descargarla se vuelve a
  comprobar el permiso.
- Se audita `dataset.download` (formato y filas) y `dataset.export` (exportación pedida).

### API de descarga (integraciones)

`GET /api/v1/datasets/{id}/data` acepta **tokens de API** con ámbito `read` (`Authorization:
Bearer cm_…`) además de la sesión web. También aceptan tokens `GET /datasets`, `GET /datasets/{id}`
y `POST /datasets/{id}/query`. Exige permiso `download` y aplica la seguridad de datos del usuario
del token. Responde siempre en *streaming* (sin exportación asíncrona), hasta
`CM_DATASETS__EXPORT_MAX_ROWS` filas, con las cabeceras `X-Row-Count` y `X-Truncated`.

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "https://cuadro.example/api/v1/datasets/12/data?format=json&columns=provincia,importe&filter=importe:ge:100&sort=-importe"
```

| Parámetro | Ejemplo |
|---|---|
| `format` | `csv` (por defecto), `json`, `xlsx` |
| `columns` | `provincia,importe` |
| `filter` (repetible) | `provincia:eq:Valencia`, `provincia:in:Valencia\|Alicante`, `fecha:between:2026-01-01\|2026-01-31`, `baja:is_null` |
| `group_by` / `aggregate` (repetible) | `group_by=provincia&aggregate=sum:importe:total&aggregate=count::filas` |
| `sort` | `-importe,provincia` (`-`: descendente) |
| `limit` / `offset` | paginación |
| `csv_delimiter` | `comma`, `semicolon`, `tab` |

Para consultas complejas, `POST` a la misma ruta con la consulta en JSON (la estructura de
`…/query` más `format` y `csv_delimiter`). Se audita como `dataset.download`, con el prefijo del
token.

## Ejecución planificada

Las consultas se ejecutan **en segundo plano**, fuera de la API, con dos procesos más
(`cuadro_mando/jobs/`, servicios `worker` y `scheduler` de compose):

- **Planificación** (`GET|PUT|DELETE /api/v1/queries/{id}/schedule`, permiso de edición):
  expresión cron de 5 campos, zona horaria (por defecto `CM_WORKER__TIMEZONE`), valores de los
  parámetros, activa o no y reintentos. La respuesta incluye la próxima ejecución.
- **Ejecutar ahora** (`POST /api/v1/queries/{id}/run`, 202): crea un snapshot `queued` y lo
  encola. Si ya hay uno en cola o en curso devuelve 409 `already_running`. Admite `values` con
  los parámetros (si no, los de la planificación; los que falten, por defecto); un valor no
  válido da 422 `invalid_parameter` con el parámetro en `detail.parameter`. Los valores resueltos
  se guardan en el snapshot desde que entra en cola, así que el historial muestra con qué valores
  se lanzó cada ejecución. En la web es el botón **Ejecutar** de la cabecera de la consulta (y
  «Ejecutar ahora» en la pestaña Planificación), que pide los valores antes de lanzarla.
- **`cuadro-mando-scheduler`**: APScheduler lee las planificaciones de la BBDD cada
  `CM_WORKER__SYNC_SECONDS` y, al vencer una, crea el snapshot `queued` y lo encola. Puede haber
  varias réplicas: un cerrojo en Redis (`cm:planificador`, renovado) hace que solo una planifique;
  si cae, otra toma el relevo.
- **`cuadro-mando-worker`**: worker de Dramatiq sobre Redis, con `CM_WORKER__THREADS` hilos. Se
  escala con más réplicas (`docker compose up --scale worker=3`).
  - **Reintentos** con espera exponencial (`CM_WORKER__MIN_BACKOFF_SECONDS` a `…_MAX_…`) solo
    si falla el origen; cada intento queda en el snapshot (`attempt`).
  - **Concurrencia por conexión**: no se ejecutan a la vez más consultas que la concurrencia máxima
    de la conexión (semáforo distribuido en Redis); el resto se reencola sin gastar
    reintentos.
- **Bajo demanda** (desactivada por defecto): con `on_demand` en la consulta, quien tiene permiso
  de **ejecución** sobre ella puede lanzarla (`POST …/run`, origen `on_demand`). Entre dos
  ejecuciones así deben pasar `on_demand_interval` segundos (300 por defecto; clave con caducidad
  en Redis, válida entre réplicas): si no, 429 `rate_limited` con `Retry-After`. Quien edita la
  consulta no tiene ese límite. Los intentos rechazados también se auditan.
- **Progreso y cancelación**: `GET …/runs` devuelve `progress_rows` de las ejecuciones en curso
  (filas escritas, publicadas por el worker tras cada lote). `POST …/runs/{id}/cancel` (quien la
  lanzó o quien edita la consulta) cancela una en cola al momento y una en curso al escribir el
  siguiente lote; también descarta sus reintentos pendientes. Se audita como `query.cancel`.
- Ambos escriben un latido en `/tmp/cuadro-mando-<proceso>.heartbeat` que comprueba el
  healthcheck (`python -m cuadro_mando.healthcheck --heartbeat <fichero>`), y otro en Redis
  (`cuadro-mando:heartbeat:<proceso>:<host>:<pid>`, caduca a los 60 s) para verlos desde la API.

### Envíos de resultados

`cuadro_mando/deliveries/` envía el resultado de las ejecuciones **planificadas** a otros
sistemas (#100): por correo, a carpetas de red, a servidores FTP y SFTP y a servicios REST. Tablas
`query_delivery` (envíos de cada consulta), `delivery_run` (entregas) y `delivery_target`
(destinos: carpetas de red, FTP, SFTP y REST).

- **API** (`/api/v1/queries/{id}/deliveries`): `GET` (permiso de edición, con la última entrega de
  cada envío y lo que el formulario necesita del correo), `POST`, `PUT /{envío}` y
  `DELETE /{envío}` (además, permiso global `deliveries.manage`), `GET /runs` (historial) y
  `DELETE /runs/{entrega}/link` (revocar un enlace) y `POST /runs/{entrega}/resend` (reenviar: una
  entrega nueva «en cola» con el mismo snapshot y `triggered_by`; 409 `in_progress` si la original
  no ha terminado y `snapshot_gone` si la retención ya borró el resultado; audita
  `delivery.resend`). Las opciones van en `options`: `to`, `cc`,
  `bcc`, `subject` y `body` en el correo, `folder` (subcarpeta, plantilla) en las carpetas, y en
  todos `csv_delimiter`, `zip` y `failure_emails`. Los envíos a una carpeta llevan `target_id`, de
  un destino del mismo tipo. Se validan al guardar (direcciones, dominios permitidos, destino y
  plantillas): 422 `invalid_delivery` con los problemas en `detail`.
- **Destinos** (`/api/v1/delivery-targets`, `connections.manage`): `GET`, `POST`, `PUT /{id}`,
  `DELETE /{id}` (409 `in_use` si lo usa algún envío), `POST /{id}/test` y `POST /test` (sin
  guardar) con el diagnóstico por pasos. `GET /available` (también con `deliveries.manage`): los
  activos, para el formulario. La credencial es una de `db_credential`, que ya no se puede borrar
  si la usa un destino. `targets.py` valida la dirección y las opciones de cada tipo
  (`check_target`; en FTP `tls`, `tls_verify`, `ca_pem` y `passive`, en SFTP `host_key`), que la
  credencial sirva para el tipo (`check_credential`: las de clave SSH, solo SFTP) y reparte la
  subida y la prueba al módulo del tipo.
- **Credenciales con clave SSH** (migración 0027): `db_credential.kind` (`password` o `ssh_key`)
  y `private_key_encrypted` (propósito `db_credential.private_key`; `rotate-secrets` también la
  vuelve a cifrar). En `POST /api/v1/db-credentials` con `kind: ssh_key` van `private_key` y, si
  la tiene, `password` como frase de paso; `PUT` admite una clave nueva y `clear_passphrase`. La
  clave se valida al guardar con `sftp.load_key` (OpenSSH, PEM o PKCS#8, RSA, ECDSA o Ed25519; 422
  `invalid_credential`) y una conexión no puede usarla (409 `credential_kind`).
- **Plantillas** (`templates.py`): `{consulta}`, `{fecha}` o `{fecha:%Y%m%d}` (hora local de
  `CM_WORKER__TIMEZONE`), `{filas}` y `{param.X}` (valores del snapshot). En los nombres de
  fichero cada valor se limpia (sin separadores ni `..`) y en el asunto se quitan los saltos de
  línea.
- **Worker**: tras un `run_query` correcto con origen `schedule`, `queue_runs` crea una entrega
  `queued` por envío activo y encola el actor `deliver`. Este genera el fichero desde el snapshot
  con `export_columns` e `iter_bytes` (hasta `CM_DATASETS__EXPORT_MAX_ROWS` filas, sin seguridad
  de fila) y lo envía. Un fallo pasajero (`DeliveryError` con `retry`: red o SMTP 4xx) se
  reintenta con las opciones de `CM_WORKER__*`; mientras quedan intentos la entrega sigue `queued`
  con el último error. Si la ejecución planificada falla del todo, `notify_failure` avisa a las
  direcciones de `failure_emails` de sus envíos.
- **Correo** (`mail.py`): `smtplib` con STARTTLS, TLS o sin cifrar y la CA de `CM_MAIL__CA_PEM`.
  Los dominios permitidos se comprueban otra vez al enviar.
- **Carpetas de red** (`smb.py`): `smbprotocol` (SMB 2/3, NTLM), con una sesión propia por entrega
  (sin la caché global de `smbclient`). Crea la subcarpeta, sube `nombre.part` y lo renombra con
  `replace` (sustituye al que haya). La subcarpeta se parte por `/` antes de sustituir las
  variables (`render_folder`), así que un valor no puede subir ni añadir carpetas. Sin conexión con
  el servidor se reintenta; con una contraseña o un recurso incorrectos, no. *Probar destino*:
  DNS, TCP, sesión y escritura y borrado de un fichero de prueba (códigos `SMB-*`).
- **FTP** (`ftp.py`): `ftplib`, por defecto FTPS explícito (`AUTH TLS` antes del usuario y
  `PROT P`) con la CA del sistema más `ca_pem`. Crea las carpetas, sube `.part` y lo renombra
  (borrando antes el anterior si el servidor no sustituye). 530 no se reintenta; los 4xx y los
  fallos de red, sí. Prueba: DNS, TCP, TLS, sesión (aviso si va sin cifrar) y escritura
  (códigos `FTP-*`).
- **SFTP** (`sftp.py`): `paramiko`, con contraseña o clave. Compara la huella SHA-256 de la clave
  del servidor con `host_key` antes de autenticarse: sin huella o con otra, la entrega falla sin
  reintentos. Sube `.part` y lo renombra con `posix-rename` si el servidor lo admite. Prueba:
  DNS, TCP, huella (aviso con `detail.fingerprint` si no hay guardada; `SFTP-huella` si no
  coincide), sesión y escritura (códigos `SFTP-*`).
- **REST** (`rest.py`): `Session` de las fuentes REST (#38), con su autenticación, cabeceras,
  proxy y CA; `Session.request` admite `send` (lo que se envía, nuevo en cada intento por si se
  renueva el token OAuth2) y `check=False`. El fichero va en *multipart* (`field_name`) o como
  cuerpo con `Content-Type` y `Content-Disposition`. 2xx es correcto; 408, 425, 429, 5xx y los
  fallos de red se reintentan (no un certificado no válido); las redirecciones no se siguen. La
  credencial es opcional con `auth: none`. Prueba: DNS, TCP, TLS (salvo por proxy), token y GET a
  `test_path` si lo hay (códigos `REST-*`).
- **Enlaces públicos** (`links.py`): si el fichero supera `CM_MAIL__MAX_ATTACHMENT_MB`, se guarda en
  `deliveries/<entrega>/<fichero>` del almacenamiento y el correo lleva
  `{CM_MAIL__PUBLIC_URL}/api/v1/public/files/<token>`. El token tiene 256 bits y solo se guarda su
  SHA-256 (`link_hash`). `GET /api/v1/public/files/{token}` no pide sesión: 404 si no existe, 410
  `link_expired` si ha caducado o se ha revocado. Cada intento se audita (`delivery.download`,
  con la IP). El planificador borra cada hora los ficheros de los enlaces caducados
  (`purga-enlaces`).
- **Auditoría**: `delivery.create`, `delivery.update` (con los cambios), `delivery.delete`,
  `delivery.send` (cada entrega y los avisos de fallo, con la ruta en las carpetas),
  `delivery.download`, `delivery.link_revoke` y `delivery_target.create`, `.update`, `.test` y
  `.delete`.

### Estado del sistema

*Administración → Estado del sistema* (`GET /api/v1/system/status`, `connections.manage`) comprueba
a la vez, en paralelo y por apartados independientes:

| Apartado | Qué comprueba |
|---|---|
| BBDD interna | Conexión y que las migraciones estén al día |
| Almacenamiento | Escritura y lectura de un fichero de prueba; espacio libre (aviso con menos de 1 GB o del 5 %) |
| Cifrado de credenciales | Clave maestra configurada, credenciales que no se pueden descifrar o pendientes de rotar |
| Configuración | Valores fijados en la administración, grupos aún sin copiar del entorno y variables del entorno que se ignoran (aviso) |
| Redis | Conexión, versión, memoria y `maxmemory-policy` (aviso si puede descartar trabajos) |
| Workers y planificador | Latidos en Redis y trabajos en cola; error si no hay workers, o si no hay planificador y hay consultas planificadas |
| LDAP y LLM | Los mismos pasos que «Probar LDAP» (sin usuario) y «Probar LLM», si están activados |
| Fuentes de datos | Cada conexión activa, con su credencial (los pasos de «Probar conexión») |
| Destinos de los envíos | Cada destino activo, con su credencial (los pasos de «Probar destino»; en carpetas, FTP y SFTP escribe y borra un fichero de prueba) |

Cada apartado trae sus pasos con pistas; los que fallan se muestran abiertos.

- **`cuadro-mando-diag`**: los mismos apartados desde la línea de comandos (`--only`, con
  `sources` y `targets` para las fuentes y los destinos; `--json`,
  `-v`; `--ldap-user U --ask-password` prueba además un usuario de LDAP). Ver
  [deploy/README.md](../docs/manual-despliegue.md#diagnóstico).
- **Al arrancar**, la API registra `configuracion_revisable` por cada problema de configuración que
  se puede detectar sin conectar (`diagnostics/config.py`).
- **Catálogo de errores**: [docs/errores-conocidos.md](../docs/errores-conocidos.md), generado con
  `uv run cuadro-mando-diag --catalog`; una prueba comprueba que está al día y que todos los códigos
  que usan los pasos están documentados.

### Apariencia

Identidad, colores, tipografía, cabecera, pie y logos (`cuadro_mando/appearance.py`, #96; diseño
en [plan de apariencia](../docs/plan-estilos.md)).

- **Almacenamiento**: en `app_config`, sin tablas propias. La fila `appearance` guarda la
  configuración. Cada imagen tiene su fila (`appearance.logo_light`, `appearance.logo_dark` y
  `appearance.favicon`), en base64 con su SHA-256. Sin fila se usan los valores por defecto, que
  son los del tema de la interfaz.
- **Colores**: los 14 tokens del manual de estilos (`marca`, `marca-oscuro`, `enlace`,
  `marca-suave`, `texto`, `texto-secundario`, `borde-control`, `fondo`, `fondo-alt`, `foco`,
  `error`, `exito`, `aviso` e `info`), en claro y en oscuro.
- **Contraste**: al guardar se rechazan con 422 `insufficient_contrast` los pares por debajo de
  WCAG 2.1 AA, y `detail` lista cada par con su razón y el mínimo:
  - 4,5:1 para el texto, el texto secundario y los enlaces sobre `fondo` y `fondo-alt`, para los
    colores de estado sobre `fondo` y para el texto sobre `marca-suave`;
  - 3:1 para el borde de los controles, el foco y la marca sobre `fondo`.

  El modo oscuro solo se comprueba con `color_scheme: "auto"`.
- **Imágenes**:
  - SVG, PNG o WebP (el favicon, SVG o PNG) de hasta 256 KB;
  - el tipo se deduce del contenido, no del nombre ni de la cabecera;
  - un SVG con `<script>`, `<foreignObject>`, `on…=` o `javascript:` se rechaza;
  - se sirven con `Content-Security-Policy: default-src 'none'; …; sandbox` y `nosniff`, así que
    un SVG no ejecuta nada aunque se abra directamente.
- **API** (`/api/v1/appearance`):
  - `GET` es pública, porque la pantalla de acceso la necesita. Lleva `ETag`, con 304 si no ha
    cambiado, y la huella de cada imagen.
  - `GET /images/{kind}` también es pública.
  - Con `appearance.manage`:
    - `PUT` (los campos que faltan toman el valor por defecto);
    - `DELETE`, que restaura los valores por defecto y conserva las imágenes;
    - `PUT`/`DELETE /images/{kind}` (multipart, campo `file`);
    - `GET /export` y `POST /import`. Importar acepta el JSON exportado, con las imágenes en
      base64 (`null` las quita), o solo la configuración, que no toca las imágenes. Valida todo
      antes de guardar nada.
- **Auditoría**: `appearance.update` e `appearance.import` (con las rutas de los valores que
  cambian, p. ej. `colors.light.marca`), `appearance.reset`, `appearance.image_update` y
  `appearance.image_delete`.

### Clave maestra y cifrado

Las contraseñas se cifran con AES-256-GCM (`cuadro_mando.crypto`) y **nunca** salen por la API ni
por la auditoría. La clave son 32 bytes en base64:

| Variable | Descripción |
|---|---|
| `CM_SECRETS__MASTER_KEY` | Clave actual (`openssl rand -base64 32` o `cuadro-mando-db generate-key`) |
| `CM_SECRETS__MASTER_KEY_FILE` | Alternativa: fichero con la clave (secreto de Docker) |
| `CM_SECRETS__PREVIOUS_KEYS` | Claves anteriores separadas por comas, solo para descifrar |

Sin clave, la aplicación arranca, pero no se pueden crear credenciales (503
`secrets_not_configured`). Si se pierde la clave, hay que volver a introducir las contraseñas.

La rotación de la clave se explica en el
[manual de despliegue](../docs/manual-despliegue.md#secretos).

## Auditoría

Tabla `audit_event`, de solo inserción: fecha, usuario (id y nombre, sin clave ajena para conservar
el histórico), acción, resultado (`success`, `failure`, `denied`), objeto (tipo, id y nombre), IP,
user-agent, `request_id`, duración y detalle JSON.

- Se registran los inicios de sesión (también los fallidos, con el motivo), los cierres de sesión,
  los cambios de contraseña y todos los cambios de administración (usuarios, cuentas de servicio,
  roles, permisos sobre objetos y tokens). Nunca se guardan contraseñas ni valores de tokens.
- Los endpoints reciben `audit: AuditDep` y llaman a `audit(AuditAction.X, actor, object_type=…,
  detail=…)`: el evento va en la misma transacción que el cambio, así que si la operación falla no
  queda registrada. Las acciones nuevas se añaden a `cuadro_mando.audit.AuditAction`.
- Uso de la aplicación:
  - `dashboard.view` (ver un cuadro publicado) y `dashboard.export`;
  - `query.run` (petición de ejecución) y `query.execute` (la ejecución en el worker, con su resultado, duración, filas, intento, origen y error);
  - `dataset.download` y `dataset.export`;
  - `api.call`: cada llamada con un token de API, con método, ruta, código de respuesta y prefijo del token. Se registra en su propia transacción al terminar la petición (también si falla); se desactiva con `CM_AUDIT__API_CALLS=false`.
- **Retención**: `CM_AUDIT__RETENTION_DAYS` (365 por defecto; 0 conserva todo). El planificador activo purga los eventos más antiguos según `CM_AUDIT__PURGE_CRON` (`30 3 * * *`, en la zona del worker) y deja un evento `audit.purge` con cuántos ha borrado. El ORM impide modificar o borrar eventos (`AuditEventImmutableError`): la purga es la única vía, con SQL directo.
- Consulta: `GET /api/v1/audit/events` (filtros por usuario, acciones, resultado, objeto y fechas
  con zona horaria) y página «Auditoría», ambas con el permiso `audit.view`.
- **Exportación**: `GET /api/v1/audit/events/export?format=csv|xlsx|json` con los mismos filtros (los más recientes primero, hasta `CM_AUDIT__EXPORT_MAX_ROWS`, 100.000; `X-Truncated` si hay más), y botón «Descargar» en la página. Se audita como `audit.export` con los filtros usados.

### Cuadro de uso de la aplicación

- **Dataset del sistema** `Auditoría (uso de la aplicación)` (`kind: system`, creado por la
  migración 0018).
  - Contiene los eventos de los últimos `CM_AUDIT__DATASET_DAYS` días (90).
  - El detalle JSON se aplana en columnas: día local, tipo de uso (acceso, visualización, descarga, ejecución, API, LLM, administración), duración, filas, formato, origen, modelo y tokens del LLM, código HTTP y error.
  - Lo regenera el planificador activo al arrancar y según `CM_AUDIT__DATASET_CRON` (cada 15 minutos), y también `POST /api/v1/audit/usage/refresh`.
- **Cuadro de mando «Uso de la aplicación»**, instalado ya publicado por la misma migración.
  - KPI de usuarios activos, vistas, descargas y errores.
  - Actividad diaria por tipo de uso y reparto por tipo.
  - Cuadros más vistos y usuarios con más actividad.
  - Ejecuciones de consultas con tiempo medio y máximo.
  - Descargas por formato y errores recientes.
  - Filtros de periodo (últimos 30 días), usuario y tipo de uso.
  - `GET /api/v1/audit/usage` devuelve su id y la fecha de los datos. La página de auditoría lo enlaza.
- **Visibilidad**: los objetos del sistema (`system_key`) los ven, con permiso de descarga, quienes
  tienen `audit.view`; se pueden compartir además con otros roles. El cuadro se puede editar y
  despublicar, pero no borrar (409 `system_object`).

## LLM (LiteLLM)

Las funciones con LLM usan un proxy **LiteLLM** con su API compatible con OpenAI
(`POST /v1/chat/completions`). Así la aplicación no depende del proveedor ni del modelo. Están
**desactivadas por defecto**: `CM_LLM__ENABLED=true` y `CM_LLM__BASE_URL` las activan.

- **Modelos por caso de uso**:
  - `CM_LLM__MODEL` es el modelo por defecto.
  - `CM_LLM__MODEL_SQL`, `CM_LLM__MODEL_DASHBOARD` y `CM_LLM__MODEL_ANALYSIS` lo sustituyen en el asistente de consultas, el de cuadros y el análisis de datos.
  - Un caso de uso sin modelo queda desactivado.
- **Red**:
  - Sin `CM_LLM__PROXY` se usan `HTTPS_PROXY` y `NO_PROXY`; con él, solo ese proxy.
  - `CM_LLM__CA_FILE` añade una CA propia a las del sistema, que ya incluyen las montadas en `/certs`.
- **Clave**: `CM_LLM__API_KEY` es una clave virtual de LiteLLM. Cada petición envía `user` con el nombre del usuario, para el control de gasto de LiteLLM.
- **Auditoría**: cada petición deja un evento `llm.request`.
  - Guarda el caso de uso, el modelo, los tokens y la duración, o el error si falla. Nunca guarda el contenido.
  - En el cuadro de uso aparece como tipo de uso «LLM», con las columnas «Modelo LLM» y «Tokens LLM».
- **API**:
  - `GET /api/v1/llm/status` dice si está activado, qué casos de uso tienen modelo y qué datos se envían (`data`); la interfaz lo usa para mostrar u ocultar las funciones y explicar qué se envía.
  - `POST /api/v1/llm/test` (`connections.manage`; en la interfaz, «Probar LLM» de *Conexiones*)
    prueba por pasos: configuración (URL con `/v1` de más, modelo, CA, clave por `http://`), ruta
    (directa o por el proxy de `CM_LLM__PROXY` / `HTTPS_PROXY`, respetando `NO_PROXY`), DNS, TCP y
    TLS, la API (`GET /v1/models` con la clave: 401 clave no válida, 404 URL equivocada, HTML en
    lugar de JSON, 502 del proxy…), que cada modelo configurado esté entre los de la clave, con
    LiteLLM la clave (`/key/info`: bloqueada, caducada o sin presupuesto) y los límites de cada
    modelo (`/model/info`: `max_tokens` frente a su salida y el contexto del análisis, ≈4
    caracteres por token, frente a su entrada) y una respuesta mínima de cada uno (con pistas para el tiempo agotado y el límite de gasto). Responde
    siempre 200 con `ok` y los pasos, también con las funciones desactivadas, para revisar la
    configuración antes de activarlas.

### Política de datos

`CM_LLM__DATA_POLICY` decide qué datos llegan al LLM. La aplicación no puede saber dónde está el
modelo: lo **declara quien la configura**.

| | `strict` (por defecto) | `local` |
|---|---|---|
| Para qué | El modelo puede estar en un tercero | El modelo no sale de la propia infraestructura |
| Análisis de un dataset que no lo ha decidido | No se permite | Se permite |
| Muestra del análisis de un dataset (`CM_LLM__SAMPLE_ROWS`) | 20 filas | 100 filas |
| Filas por componente al analizar un cuadro (`CM_LLM__COMPONENT_ROWS`) | 50 | 200 |
| Valores de ejemplo por columna en los asistentes (`CM_LLM__EXAMPLE_VALUES`) | Ninguno, aunque se configure | 5 |
| Contexto máximo del análisis (`CM_LLM__CONTEXT_CHARS`) | 30 000 caracteres | 60 000 caracteres |

- **En cualquier modo** se mantienen la seguridad del usuario (filas, agregación obligatoria, grupos mínimos), las columnas enmascaradas y la auditoría. El LLM actúa como el usuario: no puede darle datos que este no podría ver.
- **Cada dataset** puede permitir o prohibir el envío explícitamente, o dejarlo **sin decidir** y seguir la política. La migración 0020 deja sin decidir los que estaban prohibidos por defecto; los permitidos siguen permitidos.
- **Modelos locales**: suelen tener poco contexto (8k–32k tokens). Si las respuestas se cortan o empeoran, baja `CM_LLM__SAMPLE_ROWS`, `CM_LLM__COMPONENT_ROWS` o `CM_LLM__CONTEXT_CHARS`.
- **LiteLLM**: revisa que el proxy no tenga modelos de respaldo en la nube ni guarde las peticiones en sus registros si eso no se quiere.

### Asistente de consultas

`POST /api/v1/assistant/sql` propone SQL a partir de una petición en lenguaje natural. Requiere
`queries.create` o `connections.manage` y un modelo para `sql`.

- **Contexto**: la **estructura** de las tablas elegidas (hasta 30): nombres, tipos, nulabilidad y comentarios. Con la política `strict` **nunca se envían datos.**
  - Con `local`, si el usuario tiene `queries.create` (que ya le deja previsualizar cualquier SQL), se lee una muestra de 50 filas de cada tabla, con el tiempo máximo de la vista previa, y se añaden hasta `CM_LLM__EXAMPLE_VALUES` valores distintos por columna de texto o booleana (de hasta 40 caracteres). Una tabla que no se puede leer se envía sin ejemplos. La respuesta indica en `example_tables` de cuántas tablas se enviaron.
  - Sale de la caché del explorador de esquemas.
  - Se recorta a 60 000 caracteres y a 300 columnas por tabla.
  - Se puede incluir el SQL actual, para modificarlo, y los parámetros ya declarados, para que los reutilice.
- **Respuesta**: el modelo devuelve JSON con `sql` y `explanation`. También se aceptan bloques de código.
- **Validación**: el SQL pasa por las mismas reglas que el editor (una sola sentencia de lectura). Se devuelven sus parámetros y se señalan las tablas usadas que no estaban en el contexto (`unknown_tables`).
- **Revisión**: la propuesta **nunca se ejecuta ni se guarda**. En el editor de consultas, el botón «Asistente» la muestra con su explicación, y «Usar esta consulta» la lleva al editor para validarla, probarla y guardarla.
- **Auditoría**: queda un evento `llm.request` con la conexión como objeto y el número de tablas de contexto.

### Asistente de cuadros de mando

`POST /api/v1/assistant/dashboard` propone un cuadro a partir de una descripción. Requiere
`dashboards.create`, permiso de ver cada dataset y un modelo para `dashboard`.

- **Contexto**: hasta 10 datasets con sus **columnas** (nombre, tipo y etiqueta). Con la política `strict` **nunca se envían datos.**
  - Con `local` se añaden los valores más frecuentes (hasta `CM_LLM__EXAMPLE_VALUES`) de las columnas de texto o booleanas de los datasets que permiten el envío al LLM, con la seguridad del usuario y sin columnas enmascaradas. La respuesta indica en `example_datasets` de cuántos datasets se enviaron.
  - Un dataset sin datos todavía no tiene columnas y se rechaza (422 `dataset_without_data`).
- **Formato**: el modelo recibe un resumen de la especificación (tipos de componente y sus reglas, rejilla, filtros globales y atajos de fecha). Devuelve JSON con `name`, `description`, `explanation` y `spec`.
- **Validación**: se hacen arreglos mecánicos (versión, ids válidos y únicos, componentes dentro de la rejilla).
  - Después se valida con `DashboardSpec`, que es lo que publica `GET /dashboards/schema`.
  - También se valida contra las columnas reales: que existan, y que `sum` y `avg` vayan sobre columnas numéricas.
- **Corrección**: si la propuesta no es válida, se le devuelven los errores **una vez** para que la corrija. Si sigue sin haber una especificación válida: 502 con los problemas. Si solo quedan problemas de columnas, se devuelven en `issues` para revisarlos en el editor.
- **Revisión**: no se crea nada. En *Cuadros de mando*, «Con el asistente» muestra la propuesta (componentes, filtros y explicación) y permite cambiar el nombre. Después crea el cuadro **como borrador** y lo abre en el editor.
- **Auditoría**: un evento `llm.request` por petición al modelo (`attempt` 1 o 2), con el número de datasets.

### Análisis de datos con LLM

Requiere un modelo para `analysis` y, sobre todo, que el dataset lo **permita**.

- **Permiso por dataset**: lo configura quien edita el dataset en la pestaña *Seguridad* de la consulta o la tabla (`PUT /api/v1/datasets/{id}/security/llm`, auditado como `dataset.security`):
  - «Según la política», «Permitir» o «No permitir» (`allowed`: `null`, `true` o `false`). Sin decidir, se sigue la [política de datos](#política-de-datos): prohibido con `strict` y permitido con `local`;
  - **columnas enmascaradas**: sus valores nunca se envían, ni en estadísticas, ni en la muestra, ni en los cuadros, ni como ejemplos de los asistentes.
- **Dataset** (`POST /api/v1/assistant/analysis/datasets/{id}`, con pregunta opcional). Se envía un perfil calculado con la **seguridad del usuario** (filas visibles, agregación obligatoria y grupos mínimos):
  - el recuento de filas;
  - por columna: suma, media, mínimo, máximo y valores distintos;
  - los 10 valores más frecuentes de hasta 12 columnas de texto;
  - una **muestra** de hasta `CM_LLM__SAMPLE_ROWS` filas (20 con `strict` y 100 con `local`).
- **Agregación obligatoria**: si la seguridad del usuario exige datos agregados, no se envían ni mínimos, ni máximos, ni muestra, porque podrían revelar valores individuales. Los valores frecuentes solo son de columnas por las que se puede agrupar y de grupos con el tamaño mínimo.
- **Cuadro** (`POST /api/v1/assistant/analysis/dashboards/{id}`, con los valores de los filtros). Se envían los datos de los componentes tal como los ve el usuario, que ya son agregados y llevan los filtros y su seguridad:
  - hasta `CM_LLM__COMPONENT_ROWS` filas por componente (50 con `strict` y 200 con `local`);
  - solo de los datasets que lo permiten y sin columnas enmascaradas, ni las medidas sobre ellas;
  - los demás componentes se omiten y se indica cuáles.
- **Límites**: 60 columnas, 80 caracteres por valor y `CM_LLM__CONTEXT_CHARS` caracteres de contexto.
- **Respuesta**: el análisis en Markdown y **qué se ha enviado** (filas, muestra, columnas enmascaradas y componentes omitidos), que la interfaz muestra bajo el análisis.
- **Auditoría**: cada análisis es un evento `llm.request` sobre el dataset o el cuadro. Guarda el número de filas y de columnas, las enmascaradas, las filas de muestra y si había pregunta.
- **Interfaz**: el botón «Analizar con LLM» aparece en los datos de la consulta o la tabla y en el visor de cuadros, con los filtros actuales.

## BBDD interna

PostgreSQL u Oracle ≥ 19c, configurada con `CM_DATABASE__URL`. Las reglas de portabilidad de modelos y
migraciones están en [docs/bbdd-interna.md](../docs/bbdd-interna.md).

```bash
uv run cuadro-mando-db upgrade                          # aplica migraciones
uv run alembic revision --autogenerate -m "descripción"   # nueva migración
```

## Pruebas

```bash
uv run pytest -m unit                          # unitarias (sin servicios externos)
uv run pytest -m integration                   # integración con contenedores (BBDD interna PostgreSQL)
uv run pytest -m integration --internal-db=oracle
uv run pytest -m "integration and not slow"    # sin Oracle
uv run pytest --cov                            # con cobertura
```

- `tests/unit/` y `tests/integration/` se marcan automáticamente como `unit` / `integration`.
- Los servicios (PostgreSQL, MariaDB, Oracle Free, Redis, OpenLDAP con TLS) se levantan con
  [testcontainers](https://testcontainers-python.readthedocs.io/) solo si alguna prueba los usa, una vez por sesión.
  Fixtures: `postgres_db`, `mariadb_db`, `oracle_db`, `internal_db`, `redis_url`, `ldap_server`
  (ver [tests/conftest.py](tests/conftest.py)).
- Cada servicio se puede sustituir por uno existente con variables `TEST_*_URL`, por ejemplo para probar contra
  un Oracle 19c real (ver [tests/support/containers.py](tests/support/containers.py)).
- `tests/support/tls.py` genera una CA autofirmada y certificados de servidor para probar conexiones TLS.
- Sin Docker, si existe el socket de Podman del usuario (`/run/user/$UID/podman/podman.sock`) se usa
  automáticamente.
