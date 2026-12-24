# Referencia de configuración

Todas las variables de entorno de la aplicación (`CM_*`) y las que usa docker compose, con su tipo,
valor por defecto y descripción, más ejemplos para los escenarios habituales.

La [referencia](#general) se genera desde el código (`backend/src/cuadro_mando/config.py`), así que
siempre coincide con la versión instalada. Tras cambiar un ajuste, regenérala con
`make docs-config`; las pruebas fallan si no está al día.

## Cómo se configura

- **Variables de entorno** con el prefijo `CM_`. Los ajustes de una sección se separan con `__`:
  `CM_LDAP__URLS` es `urls` de la sección `ldap`. No se distinguen mayúsculas.
- **Fichero `.env`**. El backend lee el `.env` del directorio donde arranca. Con docker compose, el
  `.env` de la raíz del repositorio llega a todos los servicios del backend (`migrate`, `api`,
  `worker` y `scheduler`); `CM_ENV_FILE` permite usar otro. Parte de [`.env.example`](../.env.example).
- **Prioridad**: una variable de entorno gana al `.env`. En compose, lo que fija `environment:` en
  `compose.yaml` gana al `.env`, pero esos valores también se leen del `.env`. Por eso basta con
  escribirlos allí.
- **Tipos**:
  - Booleanos: `true` o `false`.
  - Listas: valores separados por comas (`ldaps://dc1:636,ldaps://dc2:636`) o una lista JSON
    (`["a","b"]`).
  - Rutas: se ven desde dentro del contenedor (p. ej. `/certs/ca-empresa.crt`).
- **Secretos**: las contraseñas y claves (tipo *secreto*) nunca aparecen en los logs ni en el
  diagnóstico. La clave maestra puede venir de un fichero (`CM_SECRETS__MASTER_KEY_FILE`), p. ej. un
  secreto de Docker.
- **Validación**: con un valor no válido (un tipo erróneo, LDAP activado sin `CM_LDAP__URLS`, S3 sin
  bucket…) el backend no arranca y el log dice qué variable falla. Si arranca con una configuración
  dudosa (LDAP sin TLS, sin clave maestra, cookies sin HTTPS en producción…), lo avisa en el log
  al arrancar. `cuadro-mando-diag` revisa la configuración y prueba cada integración; consulta
  [Diagnóstico de problemas](manual-despliegue.md#diagnóstico) y
  [errores conocidos](errores-conocidos.md).

### Configuración desde la administración

Las políticas y los límites (autenticación, LDAP, LLM, conexiones, datos y descargas, tablas
internas, planificador y auditoría) se gestionan en *Administración → Configuración*, sin reiniciar. En la
referencia llevan «sí» en la columna *Administración*. Para ellas el entorno solo da el **valor
inicial**:

1. `cuadro-mando-db upgrade` (el servicio `migrate`, o `CM_MIGRATE_ON_START=true`) copia a la BBDD,
   la primera vez, las que estén definidas en el entorno. Lo hace una vez por grupo y lo registra en
   la auditoría. Un grupo sin ninguna variable definida no se copia: sigue con sus valores por
   defecto hasta que se cambie en la administración.
2. Desde entonces manda el valor de la administración (o el valor por defecto, si nunca se ha
   cambiado). Si una de esas variables sigue en el entorno con otro valor, se ignora: lo avisan el
   log al arrancar, *Estado del sistema* y `cuadro-mando-diag`. Se puede quitar del `.env`.
3. Cada proceso (API, worker y planificador) aplica los cambios en 10 segundos como mucho.

La contraseña de la cuenta de servicio de LDAP y la clave del LLM se guardan cifradas con la clave
maestra (`CM_SECRETS__MASTER_KEY`). Sin ella, esos dos grupos siguen saliendo del entorno. La CA
de LDAP y del LLM puede pegarse en PEM (`ca_pem`); `CM_LDAP__CA_FILE` y `CM_LLM__CA_FILE` siguen
en el entorno, porque son rutas dentro del contenedor.

### Valores distintos en docker compose

`compose.yaml` y la imagen del backend dan otro valor por defecto a estas variables para que el
stack funcione sin `.env`:

| Variable | Con docker compose |
| --- | --- |
| `CM_ENVIRONMENT` | `development` (en producción, pon `production`: cookies solo HTTPS y sin `/api/docs`) |
| `CM_DATABASE__URL` | el PostgreSQL del compose (`postgres:5432`), o el Oracle con `compose.oracle.yaml` |
| `CM_REDIS__URL` | el Redis del compose (`redis:6379`) |
| `CM_AUTH__INITIAL_ADMIN_PASSWORD` | `Cambiar-Esta-Clave-1` (se obliga a cambiarla en el primer acceso) |
| `CM_STORAGE__PATH` | `/data/datasets` (lo fija la imagen), en el volumen `datasets-data` |

## Ejemplos

### Active Directory

Búsqueda con cuenta de servicio, varios controladores de dominio, CA interna y grupos anidados
resueltos en el servidor:

```dotenv
CM_LDAP__ENABLED=true
CM_LDAP__URLS=ldaps://dc1.empresa.local:636,ldaps://dc2.empresa.local:636
CM_LDAP__CA_FILE=/certs/ca-empresa.crt
CM_LDAP__BIND_DN=CN=svc-cuadro,OU=Servicios,DC=empresa,DC=local
CM_LDAP__BIND_PASSWORD=...
CM_LDAP__USER_SEARCH_BASE=OU=Usuarios,DC=empresa,DC=local
CM_LDAP__USER_SEARCH_FILTER=(sAMAccountName={username})
CM_LDAP__DISPLAY_NAME_ATTRIBUTE=displayName
CM_LDAP__GROUP_SEARCH_BASE=OU=Grupos,DC=empresa,DC=local
CM_LDAP__AD_MATCHING_RULE_IN_CHAIN=true
CM_LDAP__EXTRA_ATTRIBUTES=department,company
```

Sin cuenta de servicio (`bind_mode=direct`), el usuario entra con su propia contraseña, pero sin
`CM_LDAP__BIND_DN` el directorio no suele dejar leer sus grupos:

```dotenv
CM_LDAP__BIND_MODE=direct
CM_LDAP__USER_DN_TEMPLATE={username}@empresa.local
```

### OpenLDAP

```dotenv
CM_LDAP__ENABLED=true
CM_LDAP__URLS=ldap://ldap.empresa.local:389
CM_LDAP__START_TLS=true
CM_LDAP__BIND_DN=cn=lector,dc=empresa,dc=local
CM_LDAP__BIND_PASSWORD=...
CM_LDAP__USER_SEARCH_BASE=ou=people,dc=empresa,dc=local
CM_LDAP__GROUP_SEARCH_BASE=ou=groups,dc=empresa,dc=local
```

### LLM en la propia infraestructura

Un LiteLLM delante de un modelo local (Ollama, vLLM…). Con `data_policy=local` el análisis se
permite por defecto y los asistentes envían algunos valores de ejemplo:

```dotenv
CM_LLM__ENABLED=true
CM_LLM__BASE_URL=http://litellm.empresa.local:4000
CM_LLM__API_KEY=sk-...
CM_LLM__MODEL=qwen2.5-coder
CM_LLM__DATA_POLICY=local
# Los modelos locales suelen tener poco contexto: si las respuestas se cortan, baja esto.
CM_LLM__CONTEXT_CHARS=20000
CM_LLM__TIMEOUT_SECONDS=300
```

### LLM en la nube

Con la política `strict` (por defecto) los asistentes solo envían estructura (tablas, columnas y
tipos), y cada dataset decide si se puede analizar. Un modelo distinto por caso de uso, y el proxy
corporativo solo para el LLM:

```dotenv
CM_LLM__ENABLED=true
CM_LLM__BASE_URL=https://litellm.empresa.com
CM_LLM__API_KEY=sk-...
CM_LLM__MODEL=gpt-4o-mini
CM_LLM__MODEL_ANALYSIS=gpt-4o
CM_LLM__PROXY=http://proxy.empresa.local:3128
```

### Oracle como BBDD interna

Con `compose.oracle.yaml` el stack levanta un Oracle Free. Para un Oracle existente (≥ 19c), con
el nombre de servicio:

```dotenv
CM_DATABASE__URL=oracle+oracledb://cuadro_mando:...@oracle.empresa.local:1521/?service_name=CUADRO
```

El driver es `python-oracledb` en modo *thin*: no hace falta Oracle Instant Client. Más detalles en
[BBDD interna](bbdd-interna.md). Las **fuentes de datos** Oracle no se configuran aquí: se dan de
alta en la aplicación, en *Conexiones*.

### Datasets en S3 o compatible (MinIO, Ceph…)

```dotenv
CM_STORAGE__BACKEND=s3
CM_STORAGE__S3_BUCKET=cuadro-mando
CM_STORAGE__S3_ENDPOINT=minio.empresa.local:9000
CM_STORAGE__S3_ACCESS_KEY=...
CM_STORAGE__S3_SECRET_KEY=...
CM_STORAGE__S3_CA_FILE=/certs/ca-empresa.crt
```

En AWS basta con el bucket y la región (`CM_STORAGE__S3_REGION`); sin claves se usan las
credenciales del entorno (variables `AWS_*`, perfil o rol de la instancia). S3 no usa
`HTTPS_PROXY`: el proxy va en `CM_STORAGE__S3_PROXY`.

### Proxy y CAs corporativas

```dotenv
HTTP_PROXY=http://proxy.empresa.local:3128
HTTPS_PROXY=http://proxy.empresa.local:3128
NO_PROXY=.empresa.local,10.0.0.0/8
# CAs en PEM: CA_DIR se instala en las imágenes al construir; CERTS_DIR se monta en /certs.
CA_DIR=deploy/certs
CERTS_DIR=./deploy/certs
```

Más detalles en [Entornos corporativos](manual-despliegue.md#entornos-corporativos-proxy-y-cas-propias).

### Producción

```dotenv
CM_ENVIRONMENT=production
CM_SECRETS__MASTER_KEY_FILE=/run/secrets/cm_master_key
CM_AUTH__INITIAL_ADMIN_PASSWORD=...
CM_DATABASE__URL=postgresql+psycopg://cuadro_mando:...@bd.empresa.local:5432/cuadro_mando
CM_WORKER__TIMEZONE=Europe/Madrid
CM_AUDIT__RETENTION_DAYS=730
```

Delante de la web debe ir un proxy inverso con HTTPS: en `production` las cookies de sesión solo
viajan por HTTPS.

<!-- inicio:referencia (generado: no editar a mano) -->

## General

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_ENVIRONMENT` | `development` · `test` · `production` | `production` | En production se ocultan /api/docs y las cookies son solo HTTPS. |
| `CM_LOG_LEVEL` | texto | `INFO` | DEBUG, INFO, WARNING o ERROR (los logs van a la salida). |
| `CM_LOG_FORMAT` | `json` · `console` | `json` | json (una línea por evento) o console (legible). |

## BBDD interna

Variables `CM_DATABASE__*`.

BBDD interna (metadatos): PostgreSQL u Oracle ≥ 19c.

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_DATABASE__URL` | secreto | `postgresql+psycopg://cuadro_mando:cuadro_mando@localhost:5432/cuadro_mando` | URL SQLAlchemy: postgresql+psycopg://… u oracle+oracledb://u:p@host:1521/?service_name=… |
| `CM_DATABASE__POOL_SIZE` | entero | `5` | Conexiones permanentes del pool por proceso. |
| `CM_DATABASE__MAX_OVERFLOW` | entero | `10` | Conexiones adicionales que se abren en picos de uso. |
| `CM_DATABASE__POOL_RECYCLE_SECONDS` | entero | `1800` | Renueva las conexiones más antiguas (cortafuegos que cortan las inactivas). |
| `CM_DATABASE__ECHO` | `true` · `false` | `false` | Registrar cada sentencia SQL (solo depuración). |
| `CM_DATABASE__ORACLE_COMPAT_VERSION` | lista JSON de enteros | `[19]` | Versión de Oracle con la que se comporta el dialecto aunque el servidor sea más moderno. Garantiza que el esquema generado sea compatible con 19c. |

## Redis

Variables `CM_REDIS__*`.

Redis: cola de trabajos y caché.

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_REDIS__URL` | secreto | `redis://localhost:6379/0` | redis://[usuario:clave@]host:puerto/bbdd (rediss:// con TLS). |

## API

Variables `CM_API__*`.

Servidor HTTP de la API.

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_API__HOST` | texto | `0.0.0.0` | Dirección en la que escucha la API. |
| `CM_API__PORT` | entero | `8000` | Puerto de la API (también lo usa el healthcheck). |
| `CM_API__ROOT_PATH` | texto | vacío | Prefijo si la API se publica tras un proxy inverso en una subruta. |
| `CM_API__WORKERS` | entero, ≥ 1 | `1` | Procesos de la API (uvicorn). |

## Autenticación y sesiones

Variables `CM_AUTH__*`.

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_AUTH__SESSION_IDLE_MINUTES` | entero | `120` | sí | Caducidad por inactividad. |
| `CM_AUTH__SESSION_MAX_HOURS` | entero | `12` | sí | Duración máxima de una sesión. |
| `CM_AUTH__COOKIE_SECURE` | `true` · `false` | — | no | Cookies solo por HTTPS. Por defecto, sí en producción. |
| `CM_AUTH__PASSWORD_MIN_LENGTH` | entero | `12` | sí | Longitud mínima de las contraseñas de usuarios locales. |
| `CM_AUTH__PASSWORD_MIN_CLASSES` | entero, ≥ 0 y ≤ 4 | `3` | sí | Tipos de carácter exigidos (minúsculas, mayúsculas, dígitos, otros). |
| `CM_AUTH__MAX_FAILED_LOGINS` | entero | `5` | sí | Intentos fallidos antes de bloquear. |
| `CM_AUTH__LOCKOUT_MINUTES` | entero | `15` | sí | Minutos de bloqueo; un superusuario puede desbloquear antes. |
| `CM_AUTH__API_TOKEN_MAX_DAYS` | entero, ≥ 1 | `365` | sí | Caducidad máxima de los tokens de API. |
| `CM_AUTH__INITIAL_ADMIN_USERNAME` | texto | `admin` | no | Nombre del superusuario que se crea al arrancar. |
| `CM_AUTH__INITIAL_ADMIN_PASSWORD` | secreto | — | no | Si se define y no existe ningún usuario, se crea un superusuario con esta contraseña (deberá cambiarla en el primer acceso). Sin valor no se crea. |

## LDAP / Active Directory

Variables `CM_LDAP__*`.

Autenticación contra LDAP / Active Directory.

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_LDAP__ENABLED` | `true` · `false` | `false` | sí | Permite entrar con usuarios del directorio. |
| `CM_LDAP__URLS` | lista, por comas | — | sí | ldap:// o ldaps://, separadas por comas; las siguientes son de respaldo. |
| `CM_LDAP__START_TLS` | `true` · `false` | `false` | sí | StartTLS sobre ldap://. |
| `CM_LDAP__CA_FILE` | ruta | — | no | CA para validar el servidor (por defecto, las del sistema). |
| `CM_LDAP__CA_PEM` | texto | — | sí | CA en PEM (el texto del certificado), además de las del sistema y ca_file. |
| `CM_LDAP__TLS_VERIFY` | `true` · `false` | `true` | sí | Desactivar solo para pruebas. |
| `CM_LDAP__TIMEOUT_SECONDS` | entero, ≥ 1 | `10` | sí | Tiempo máximo de conexión y de cada operación. |
| `CM_LDAP__BIND_MODE` | `direct` · `search` | `search` | sí | search: busca el usuario con la cuenta de servicio y valida su contraseña con su DN. direct: valida la contraseña con el DN de user_dn_template. |
| `CM_LDAP__USER_DN_TEMPLATE` | texto | — | sí | Modo direct: uid={username},ou=usuarios,dc=… o {username}@dominio (AD). |
| `CM_LDAP__BIND_DN` | texto | — | sí | Cuenta de servicio: obligatoria en modo search; en direct, para leer grupos. |
| `CM_LDAP__BIND_PASSWORD` | secreto | — | sí | Contraseña de la cuenta de servicio. |
| `CM_LDAP__USER_SEARCH_BASE` | texto | vacío | sí | DN desde el que se buscan los usuarios (obligatorio con LDAP). |
| `CM_LDAP__USER_SEARCH_FILTER` | texto | `(uid={username})` | sí | AD: (sAMAccountName={username}) o (userPrincipalName={username}). |
| `CM_LDAP__DISPLAY_NAME_ATTRIBUTE` | texto | `cn` | sí | Atributo con el nombre a mostrar (AD: displayName). |
| `CM_LDAP__EMAIL_ATTRIBUTE` | texto | `mail` | sí | Atributo con el correo. |
| `CM_LDAP__EXTRA_ATTRIBUTES` | lista, por comas | — | sí | Atributos que se guardan en el usuario (p. ej. para reglas de fila). |
| `CM_LDAP__GROUP_SEARCH_BASE` | texto | — | sí | Sin valor no se leen grupos (ni se sincronizan roles). |
| `CM_LDAP__GROUP_FILTER` | texto | `(\|(objectClass=groupOfNames)(objectClass=groupOfUniqueNames)(objectClass=group))` | sí | Filtro de los objetos que son grupos. |
| `CM_LDAP__GROUP_MEMBER_ATTRIBUTE` | texto | `member` | sí | Atributo del grupo con los DN de sus miembros. |
| `CM_LDAP__GROUP_NAME_ATTRIBUTE` | texto | `cn` | sí | Atributo con el nombre del grupo (el que se asocia a roles). |
| `CM_LDAP__NESTED_GROUPS` | `true` · `false` | `true` | sí | Incluir grupos de grupos (búsqueda recursiva, hasta 10 niveles). |
| `CM_LDAP__AD_MATCHING_RULE_IN_CHAIN` | `true` · `false` | `false` | sí | AD: resolver grupos anidados en el servidor (LDAP_MATCHING_RULE_IN_CHAIN). |
| `CM_LDAP__REQUIRED_GROUP` | texto | — | sí | Solo pueden entrar los miembros de este grupo (DN o nombre). |
| `CM_LDAP__AUTO_CREATE_USERS` | `true` · `false` | `true` | sí | Alta automática en el primer acceso; si no, hay que darlos de alta antes. |

## Secretos

Variables `CM_SECRETS__*`.

Cifrado de secretos guardados en la BBDD interna (contraseñas de las fuentes de datos).

La clave maestra son 32 bytes en base64 (`openssl rand -base64 32`). Para rotarla se pone la
nueva en `master_key`, la anterior en `previous_keys` y se ejecuta
`cuadro-mando-db rotate-secrets`; después se puede quitar la anterior.

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_SECRETS__MASTER_KEY` | secreto | — | Clave maestra: 32 bytes en base64 (openssl rand -base64 32). |
| `CM_SECRETS__MASTER_KEY_FILE` | ruta | — | Fichero con la clave maestra (p. ej. un secreto de Docker). |
| `CM_SECRETS__PREVIOUS_KEYS` | lista de secretos, por comas | — | Claves anteriores, separadas por comas: solo para descifrar. |

## Conexiones a las fuentes de datos

Variables `CM_CONNECTIONS__*`.

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_CONNECTIONS__TEST_TIMEOUT_SECONDS` | entero, ≥ 1 y ≤ 120 | `10` | sí | Tiempo máximo de «probar conexión». |
| `CM_CONNECTIONS__CONNECT_TIMEOUT_SECONDS` | entero, ≥ 1 y ≤ 300 | `15` | sí | Tiempo máximo para conectar con una fuente. |
| `CM_CONNECTIONS__QUERY_TIMEOUT_SECONDS` | entero, ≥ 1 | `600` | sí | Tiempo máximo de una consulta (por defecto). |
| `CM_CONNECTIONS__MAX_ROWS` | entero, ≥ 1 | `5000000` | sí | Filas como máximo de un resultado (por defecto); se marca como truncado. |
| `CM_CONNECTIONS__FETCH_BATCH_SIZE` | entero, ≥ 100 y ≤ 1000000 | `10000` | no | Filas que se leen de la fuente por lote. |
| `CM_CONNECTIONS__POOL_MAX_SIZE` | entero, ≥ 1 y ≤ 100 | `4` | sí | Consultas simultáneas por conexión (por defecto). |
| `CM_CONNECTIONS__POOL_ACQUIRE_TIMEOUT_SECONDS` | número, ≥ 0 | `30` | sí | Espera máxima por una conexión libre (después, 503 connection_busy). |
| `CM_CONNECTIONS__POOL_IDLE_SECONDS` | número, ≥ 0 | `300` | no | Se cierran las conexiones inactivas más tiempo. |
| `CM_CONNECTIONS__SCHEMA_CACHE_SECONDS` | entero, ≥ 0 | `3600` | sí | Caché de esquemas, tablas y columnas de las fuentes. |
| `CM_CONNECTIONS__PREVIEW_ROWS` | entero, ≥ 1 y ≤ 10000 | `100` | sí | Filas por defecto de la vista previa. |
| `CM_CONNECTIONS__PREVIEW_MAX_ROWS` | entero, ≥ 1 y ≤ 10000 | `1000` | sí | Filas como máximo de la vista previa. |
| `CM_CONNECTIONS__PREVIEW_TIMEOUT_SECONDS` | entero, ≥ 1 y ≤ 3600 | `30` | sí | Tiempo máximo de la vista previa. |

## Almacenamiento de los datasets

Variables `CM_STORAGE__*`.

Dónde se guardan los datasets (ficheros Parquet): volumen local o almacenamiento S3.

S3 admite servicios compatibles (MinIO, Ceph…) con `s3_endpoint`, una CA propia con
`s3_ca_file` y un proxy con `s3_proxy` (no se usan las variables `HTTPS_PROXY`).

| Variable | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `CM_STORAGE__BACKEND` | `local` · `s3` | `local` | local (directorio o volumen) o s3. |
| `CM_STORAGE__PATH` | ruta | `data/datasets` | Directorio de los datasets (backend local). |
| `CM_STORAGE__S3_BUCKET` | texto | — | Bucket (obligatorio con s3). |
| `CM_STORAGE__S3_PREFIX` | texto | `datasets` | Prefijo de las claves en el bucket. |
| `CM_STORAGE__S3_ENDPOINT` | texto | — | Host[:puerto] de un servicio compatible (sin esquema). |
| `CM_STORAGE__S3_SCHEME` | texto | `https` | https o http (con s3_endpoint). |
| `CM_STORAGE__S3_REGION` | texto | — | Región (p. ej. eu-west-1). |
| `CM_STORAGE__S3_ACCESS_KEY` | secreto | — | Clave de acceso (sin ella, la cadena estándar de AWS). |
| `CM_STORAGE__S3_SECRET_KEY` | secreto | — | Clave secreta. |
| `CM_STORAGE__S3_CA_FILE` | ruta | — | CA en PEM para el endpoint. |
| `CM_STORAGE__S3_PROXY` | texto | — | Proxy HTTP(S), p. ej. http://proxy:3128 |
| `CM_STORAGE__S3_FORCE_PATH_STYLE` | `true` · `false` | `true` | Rutas tipo endpoint/bucket/clave (lo habitual fuera de AWS). |

## Datasets y descargas

Variables `CM_DATASETS__*`.

Snapshots de consultas y consultas sobre ellos (DuckDB).

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_DATASETS__KEEP_SNAPSHOTS` | entero, ≥ 1 y ≤ 1000 | `3` | sí | Snapshots correctos más recientes que se conservan siempre por consulta. |
| `CM_DATASETS__RETENTION_DAILY` | entero, ≥ 0 y ≤ 3660 | `0` | sí | Retención diaria: el último snapshot de cada uno de estos días más recientes. |
| `CM_DATASETS__RETENTION_WEEKLY` | entero, ≥ 0 y ≤ 520 | `0` | sí | Retención semanal: el último de cada semana (ISO). |
| `CM_DATASETS__RETENTION_MONTHLY` | entero, ≥ 0 y ≤ 1200 | `0` | sí | Retención mensual: el último de cada mes. |
| `CM_DATASETS__QUERY_MAX_ROWS` | entero, ≥ 1 y ≤ 1000000 | `10000` | sí | Filas como máximo por consulta. |
| `CM_DATASETS__DUCKDB_MEMORY_LIMIT` | texto | `1GB` | no | Memoria de DuckDB. |
| `CM_DATASETS__DUCKDB_THREADS` | entero, ≥ 1 y ≤ 64 | `2` | no | Hilos de DuckDB por consulta sobre un dataset. |
| `CM_DATASETS__WRITE_ROW_GROUP_SIZE` | entero, ≥ 1000 | `100000` | no | Filas por grupo en los ficheros Parquet. |
| `CM_DATASETS__EXPORT_MAX_ROWS` | entero, ≥ 1 y ≤ 50000000 | `1000000` | sí | Filas como máximo por exportación. |
| `CM_DATASETS__EXPORT_SYNC_MAX_ROWS` | entero, ≥ 0 | `100000` | sí | Por encima de estas filas, la exportación la prepara un worker y se avisa. |
| `CM_DATASETS__EXPORT_TTL_HOURS` | entero, ≥ 1 y ≤ 720 | `24` | sí | Horas que se conservan las exportaciones. |

## Tablas internas

Variables `CM_TABLES__*`.

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_TABLES__MAX_ROWS` | entero, ≥ 1 y ≤ 5000000 | `100000` | sí | Filas como máximo por tabla interna. |
| `CM_TABLES__IMPORT_MAX_BYTES` | entero, ≥ 1024 | `20971520` | sí | Tamaño máximo de un fichero a importar. |

## Planificador y workers

Variables `CM_WORKER__*`.

Planificador y workers que ejecutan las consultas (Dramatiq sobre Redis).

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_WORKER__TIMEZONE` | texto | `Europe/Madrid` | sí | Zona horaria por defecto de las planificaciones. |
| `CM_WORKER__THREADS` | entero, ≥ 1 y ≤ 64 | `2` | no | Hilos por proceso worker. |
| `CM_WORKER__MAX_RETRIES` | entero, ≥ 0 y ≤ 20 | `3` | sí | Reintentos por defecto si falla la fuente. |
| `CM_WORKER__MIN_BACKOFF_SECONDS` | entero, ≥ 1 | `30` | sí | Espera antes del 1.er reintento. |
| `CM_WORKER__MAX_BACKOFF_SECONDS` | entero, ≥ 1 | `900` | sí | Espera máxima entre reintentos. |
| `CM_WORKER__BUSY_RETRY_SECONDS` | entero, ≥ 1 | `15` | sí | Espera si la conexión ya tiene el máximo de consultas. |
| `CM_WORKER__SYNC_SECONDS` | entero, ≥ 5 | `30` | no | Cada cuánto lee el planificador los cambios de planificación. |
| `CM_WORKER__LOCK_SECONDS` | entero, ≥ 10 | `60` | no | Validez del cerrojo del planificador (instancia única). |
| `CM_WORKER__QUEUE` | texto | `consultas` | no | Cola de Redis (una distinta por instalación si comparten Redis). |

## Auditoría

Variables `CM_AUDIT__*`.

Auditoría: retención, llamadas a la API y exportación.

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_AUDIT__RETENTION_DAYS` | entero, ≥ 0 y ≤ 36500 | `365` | sí | Días que se conservan los eventos; 0, sin purga (se guardan siempre). |
| `CM_AUDIT__PURGE_CRON` | texto | `30 3 * * *` | sí | Cuándo purga el planificador los eventos antiguos (cron, zona del worker). |
| `CM_AUDIT__API_CALLS` | `true` · `false` | `true` | sí | Registrar cada llamada a la API hecha con un token. |
| `CM_AUDIT__EXPORT_MAX_ROWS` | entero, ≥ 1 y ≤ 1000000 | `100000` | sí | Eventos como máximo por exportación. |
| `CM_AUDIT__DATASET_DAYS` | entero, ≥ 1 y ≤ 3660 | `90` | sí | Días de eventos en el dataset de uso. |
| `CM_AUDIT__DATASET_CRON` | texto | `*/15 * * * *` | sí | Cuándo regenera el planificador el dataset de uso (cron, zona del worker). |

## LLM

Variables `CM_LLM__*`.

Funciones con LLM a través de un proxy LiteLLM (API compatible con OpenAI).

Desactivadas por defecto. Sin `proxy` se usan `HTTPS_PROXY` / `NO_PROXY`; `ca_file`
añade una CA propia a las del sistema (que ya incluyen las montadas en `/certs`).

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_LLM__ENABLED` | `true` · `false` | `false` | sí | Activa las funciones con LLM. |
| `CM_LLM__BASE_URL` | texto | — | sí | URL del proxy LiteLLM, p. ej. https://litellm.empresa.local |
| `CM_LLM__API_KEY` | secreto | — | sí | Clave virtual de LiteLLM. |
| `CM_LLM__MODEL` | texto | — | sí | Modelo por defecto (nombre del modelo en LiteLLM). |
| `CM_LLM__MODEL_SQL` | texto | — | sí | Modelo del asistente de consultas. |
| `CM_LLM__MODEL_DASHBOARD` | texto | — | sí | Modelo del asistente de cuadros de mando. |
| `CM_LLM__MODEL_ANALYSIS` | texto | — | sí | Modelo del análisis de datos. |
| `CM_LLM__TIMEOUT_SECONDS` | número, > 0 y ≤ 1800 | `120` | sí | Tiempo máximo de una respuesta del LLM. |
| `CM_LLM__MAX_TOKENS` | entero, ≥ 1 y ≤ 200000 | `2000` | sí | Tokens de respuesta. |
| `CM_LLM__TEMPERATURE` | número, ≥ 0 y ≤ 2 | `0.2` | sí | Temperatura: más baja, respuestas más deterministas. |
| `CM_LLM__PROXY` | texto | — | sí | Proxy HTTP(S) solo para el LLM, p. ej. http://proxy:3128 |
| `CM_LLM__CA_FILE` | ruta | — | no | CA en PEM del proxy LiteLLM. |
| `CM_LLM__CA_PEM` | texto | — | sí | CA del proxy LiteLLM en PEM (el texto del certificado), además de ca_file. |
| `CM_LLM__TLS_VERIFY` | `true` · `false` | `true` | sí | Desactivar solo para pruebas. |
| `CM_LLM__DATA_POLICY` | `strict` · `local` | `strict` | sí | strict: los asistentes solo envían estructura y el análisis se permite dataset a dataset. local (modelo en la propia infraestructura): análisis permitido por defecto, muestras mayores y valores de ejemplo en los asistentes. |
| `CM_LLM__SAMPLE_ROWS` | entero, ≥ 0 y ≤ 1000 | — | sí | Filas de muestra del análisis de un dataset. Sin valor, el de la política: 20 (strict) o 100 (local). |
| `CM_LLM__COMPONENT_ROWS` | entero, ≥ 1 y ≤ 5000 | — | sí | Filas por componente al analizar un cuadro. Sin valor, el de la política: 50 (strict) o 200 (local). |
| `CM_LLM__EXAMPLE_VALUES` | entero, ≥ 0 y ≤ 20 | — | sí | Valores de ejemplo por columna en los asistentes (solo en modo local). Sin valor, el de la política: 0 (strict) o 5 (local). |
| `CM_LLM__CONTEXT_CHARS` | entero, ≥ 1000 y ≤ 1000000 | — | sí | Tamaño máximo del contexto del análisis. Sin valor, el de la política: 30000 (strict) o 60000 (local). |

## Correo

Variables `CM_MAIL__*`.

Correo: servidor SMTP de los envíos y enlaces públicos de los ficheros grandes (#100).

Las marcadas con «sí» en *Administración* se gestionan en *Administración → Configuración*: la variable solo da el valor inicial, que se copia a la BBDD en el primer arranque (ver [Configuración desde la administración](#configuración-desde-la-administración)).

| Variable | Tipo | Por defecto | Administración | Descripción |
| --- | --- | --- | --- | --- |
| `CM_MAIL__ENABLED` | `true` · `false` | `false` | sí | Permite los envíos por correo. |
| `CM_MAIL__HOST` | texto | — | sí | Servidor SMTP, p. ej. smtp.empresa.local |
| `CM_MAIL__PORT` | entero, ≥ 1 y ≤ 65535 | `587` | sí | Puerto: 587 (STARTTLS), 465 (TLS). |
| `CM_MAIL__SECURITY` | `starttls` · `tls` · `none` | `starttls` | sí | starttls, tls o none (sin cifrar). |
| `CM_MAIL__USERNAME` | texto | — | sí | Usuario del servidor (si lo pide). |
| `CM_MAIL__PASSWORD` | secreto | — | sí | Contraseña del servidor SMTP. |
| `CM_MAIL__FROM_ADDRESS` | texto | — | sí | Remitente de los envíos, p. ej. cuadro-mando@empresa.es |
| `CM_MAIL__FROM_NAME` | texto | `Cuadro de mando` | sí | Nombre del remitente. |
| `CM_MAIL__CA_PEM` | texto | — | sí | CA del servidor SMTP en PEM, además de las del sistema. |
| `CM_MAIL__TLS_VERIFY` | `true` · `false` | `true` | sí | Desactivar solo para pruebas. |
| `CM_MAIL__TIMEOUT_SECONDS` | número, > 0 y ≤ 600 | `30` | sí | Tiempo máximo de cada operación con el servidor. |
| `CM_MAIL__MAX_ATTACHMENT_MB` | entero, ≥ 1 y ≤ 100 | `10` | sí | Tamaño máximo del adjunto; por encima, el correo lleva un enlace de descarga. |
| `CM_MAIL__ALLOWED_DOMAINS` | lista, por comas | — | sí | Dominios a los que se puede enviar, separados por comas; vacío, cualquiera. |
| `CM_MAIL__PUBLIC_URL` | texto | — | sí | URL pública de la aplicación para los enlaces, p. ej. https://cuadro.empresa.es |
| `CM_MAIL__LINK_DAYS` | entero, ≥ 1 y ≤ 90 | `7` | sí | Días que vale un enlace público de descarga. |

## Variables de las imágenes

Las leen los puntos de entrada de los contenedores al arrancar, no la aplicación.

| Variable | Descripción |
| --- | --- |
| `CM_MIGRATE_ON_START` | Backend: con `true`, la orden `api` aplica las migraciones antes de arrancar (útil sin un servicio `migrate` aparte, p. ej. en Kubernetes con una réplica). |
| `CM_EXTRA_CA_DIR` | Backend: carpeta con CAs en PEM que se añaden a las del sistema al arrancar; por defecto `/certs`. |
| `API_UPSTREAM` | Frontend: URL de la API a la que nginx reenvía `/api` y `/health`; por defecto `http://api:8000`. En Kubernetes, el nombre completo del servicio. |

## Variables de docker compose

No las lee la aplicación: las usa `compose.yaml` al construir y arrancar los servicios.

| Variable | Descripción |
| --- | --- |
| `CM_ENV_FILE` | Fichero con las variables `CM_*` que se pasan al backend (por defecto `.env`). |
| `HTTP_PROXY` | Proxy HTTP para construir las imágenes y para las salidas del backend. |
| `HTTPS_PROXY` | Proxy HTTPS, como `HTTP_PROXY`. |
| `NO_PROXY` | Destinos sin proxy; los servicios internos del compose se añaden siempre. |
| `CA_DIR` | Carpeta (relativa a la raíz del repositorio) con CAs en PEM que se instalan en las imágenes al construirlas. |
| `CERTS_DIR` | Carpeta del host con CAs en PEM que se monta en `/certs` del backend al ejecutar. |
| `HTTP_PORT` | Puerto (o `ip:puerto`) publicado de la web; por defecto `8080`. |
| `API_PORT` | Puerto publicado de la API; por defecto `127.0.0.1:8000` (solo local). |
| `IMAGE_PREFIX` | Prefijo de las imágenes de la aplicación (p. ej. un registro interno). |
| `TAG` | Etiqueta de las imágenes de la aplicación; por defecto `dev`. |
| `POSTGRES_IMAGE` | Imagen de PostgreSQL (para usar un registro interno o un espejo). |
| `REDIS_IMAGE` | Imagen de Redis. |
| `ORACLE_IMAGE` | Imagen de Oracle (con `compose.oracle.yaml`). |

<!-- fin:referencia -->
