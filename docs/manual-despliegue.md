# Manual de despliegue

Para quien instala, actualiza y mantiene la aplicación. Las variables de configuración están en la
[referencia de configuración](configuracion.md); la gestión desde la aplicación (usuarios,
conexiones, permisos…) está en el [manual de administración](manual-administracion.md).

## Arquitectura

```mermaid
flowchart LR
    navegador([Navegador]) -->|HTTPS| proxy[Proxy inverso<br/>con TLS]
    integraciones([Integraciones<br/>con token]) -->|HTTPS| proxy
    proxy -->|:8080| frontend[frontend<br/>nginx + SPA]
    frontend -->|/api| api[api<br/>FastAPI]
    api --> bd[(BBDD interna<br/>PostgreSQL u Oracle)]
    api --> redis[(Redis<br/>cola)]
    api --> datos[(Datasets<br/>volumen o S3)]
    scheduler[scheduler] --> redis
    scheduler --> bd
    worker[worker ×N] --> redis
    worker --> bd
    worker --> datos
    worker -->|SQL de solo lectura| fuentes[(Fuentes de datos<br/>Oracle, PostgreSQL, MySQL)]
    api -.-> ldap[(LDAP / AD)]
    api -.-> llm[LiteLLM]
```

| Servicio | Imagen | Qué hace | Réplicas |
| --- | --- | --- | --- |
| `frontend` | `cuadro-mando-frontend` | Sirve la web (nginx sin privilegios, puerto 8080) y reenvía `/api` y `/health` a la API | Las que se quiera |
| `api` | `cuadro-mando-backend` | API REST, sesiones, vista previa de consultas y consultas sobre los datasets | Las que se quiera (sin estado) |
| `worker` | `cuadro-mando-backend` | Ejecuta las consultas contra las fuentes y guarda el resultado (snapshot) | Escalable (`--scale worker=3`) |
| `scheduler` | `cuadro-mando-backend` | Lanza las consultas planificadas, purga la auditoría y regenera el cuadro de uso | Una o más (solo planifica una, con un cerrojo en Redis) |
| `migrate` | `cuadro-mando-backend` | Aplica las migraciones de la BBDD interna y termina | Una, antes de las demás |
| `postgres` u `oracle` | Oficiales | BBDD interna: usuarios, consultas, cuadros, tablas internas, auditoría… | Una (o una externa) |
| `redis` | Oficial | Cola de ejecuciones, cerrojos, límites y latidos de los procesos | Una |

**Datos persistentes**:

| Dónde | Qué guarda | Volumen en compose |
| --- | --- | --- |
| BBDD interna | Todo lo que se crea en la aplicación, incluidas las filas de las tablas internas y la auditoría | `postgres-data` u `oracle-data` |
| Almacenamiento de datasets | Resultados de las consultas (Parquet) y descargas preparadas | `datasets-data` (o un bucket S3) |
| `.env` y la clave maestra | Configuración; la clave cifra las contraseñas de las fuentes | Fuera de los contenedores |

Redis arranca sin persistencia: no hay que copiarlo. Si se reinicia, se pierden las ejecuciones que
estaban en cola.

**Puertos**: la web en `HTTP_PORT` (8080). La API se publica solo en `127.0.0.1:8000`, para
diagnóstico; en producción no hace falta publicarla, porque el frontend ya la reenvía.

## Requisitos

- Docker Engine con **Docker Compose ≥ 2.24**, o Podman con `docker compose` (ver [Podman](#podman)).
- 2 CPU y 4 GB de RAM para empezar; más memoria si hay consultas grandes (DuckDB usa hasta
  `CM_DATASETS__DUCKDB_MEMORY_LIMIT` por proceso) o muchos workers.
- Disco para los datasets: cada consulta guarda sus últimos `CM_DATASETS__KEEP_SNAPSHOTS` resultados
  (3), más los que conserve la retención diaria, semanal y mensual si se activa (ver
  [Retención de resultados](manual-administracion.md#retención-de-resultados)).
- Acceso de red desde los contenedores a las fuentes de datos, al LDAP y al LiteLLM, si se usan.

## Instalación

```bash
git clone <repositorio> cuadro-mando && cd cuadro-mando
cp .env.example .env              # y edítalo: ver «Producción» más abajo
docker compose up -d --build --wait
```

Abre `http://servidor:8080` y entra con `admin` y la contraseña de
`CM_AUTH__INITIAL_ADMIN_PASSWORD` (sin `.env`, `Cambiar-Esta-Clave-1`). La aplicación obliga a
cambiarla en el primer acceso. El superusuario solo se crea si la BBDD interna no tiene usuarios.

Con la **BBDD interna en Oracle** (Oracle Free en un contenedor):

```bash
docker compose -f compose.yaml -f compose.oracle.yaml up -d --build --wait
```

Para usar un PostgreSQL u Oracle **existente**, indica `CM_DATABASE__URL` en el `.env` y quita la
dependencia del contenedor de la BBDD con un `compose.override.yaml` (compose lo lee solo):

```yaml
services:
  migrate:
    depends_on: !reset []
```

Después levanta todo menos la BBDD: `docker compose up -d --build --wait migrate api worker
scheduler frontend redis`. El usuario de la BBDD necesita permiso para crear tablas en su esquema,
porque las migraciones crean y modifican la estructura. Requisitos y reglas de la BBDD interna:
[bbdd-interna.md](bbdd-interna.md).

### Windows

Funciona con Docker Desktop (motor WSL 2) y PowerShell, con las mismas órdenes.

- El repositorio fuerza finales de línea LF (`.gitattributes`) y la imagen del backend quita los
  `\r` del entrypoint al construirse. Un clon antiguo hecho con `core.autocrlf=true` fallaba con
  `exec /usr/local/bin/entrypoint: no such file or directory`; basta con reconstruir
  (`docker compose up -d --build`). Para dejar además los ficheros en LF:

  ```powershell
  git pull
  git rm -r --cached .
  git reset --hard
  ```

- El `.env` debe estar en la raíz del repositorio, junto a `compose.yaml`, y llamarse exactamente
  `.env`: el Explorador de Windows puede guardarlo como `.env.txt`. Para comprobar que las
  variables llegan: `docker compose exec api env | findstr CM_`.
- Las rutas de `CERTS_DIR` y `CA_DIR` van con `/` y relativas a la raíz (`./deploy/certs`).

### Podman

```bash
systemctl --user enable --now podman.socket
export DOCKER_HOST=unix:///run/user/$UID/podman/podman.sock
docker compose up -d --build --wait
```

Podman (buildah) genera imágenes OCI, que descartan `HEALTHCHECK`; por eso los healthchecks están
también en `compose.yaml`.

## Producción

Lista mínima:

1. **`CM_ENVIRONMENT=production`**: cookies solo por HTTPS y sin la documentación interactiva de la
   API. compose usa `development` por defecto.
2. **Clave maestra** (`CM_SECRETS__MASTER_KEY` o, mejor, `CM_SECRETS__MASTER_KEY_FILE` con un
   secreto de Docker). Sin ella no se pueden guardar las contraseñas de las fuentes. Genérala con
   `openssl rand -base64 32` y **guárdala aparte**: si se pierde, hay que volver a escribir todas
   las contraseñas de las credenciales.
3. **Contraseña inicial** del superusuario (`CM_AUTH__INITIAL_ADMIN_PASSWORD`), o cámbiala nada más
   instalar.
4. **HTTPS** con un proxy inverso delante (ver abajo).
5. **BBDD interna** con contraseña propia y copias de seguridad. La del compose (`cuadro_mando` /
   `cuadro_mando`) es solo para empezar.
6. **Zona horaria** de las planificaciones (`CM_WORKER__TIMEZONE`, por defecto `Europe/Madrid`).
7. Comprueba la instalación con *Administración → Estado del sistema* o con
   `docker compose run --rm api diag` (ver [Diagnóstico](#diagnóstico)).

Los contenedores del backend ya se ejecutan sin root (UID 10001), con el sistema de ficheros de solo
lectura, `/tmp` en memoria y `no-new-privileges`.

### Proxy inverso con HTTPS

El proxy reenvía todo al servicio `frontend` (puerto 8080), que sirve la web y pasa `/api` a la
API. Ejemplo con nginx:

```nginx
server {
    listen 443 ssl;
    server_name cuadros.empresa.local;
    ssl_certificate     /etc/nginx/tls/cuadros.crt;
    ssl_certificate_key /etc/nginx/tls/cuadros.key;

    client_max_body_size 100m;   # importaciones de ficheros
    proxy_read_timeout 300s;     # descargas grandes y vistas previas lentas

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_buffering off;     # las descargas se envían en streaming
    }
}
```

- La IP del usuario que guarda la auditoría sale de `X-Forwarded-For`.
- Para publicar en una subruta (`https://servidor/cuadros/`), indica `CM_API__ROOT_PATH`.
- Publica `HTTP_PORT` solo en la interfaz que usa el proxy (`HTTP_PORT=127.0.0.1:8080`).

### Escalado

- **Workers**: `docker compose up -d --scale worker=3`. Cada uno ejecuta `CM_WORKER__THREADS`
  consultas a la vez (2). La concurrencia de cada conexión la limita su propio ajuste
  («Consultas simultáneas»), aunque haya más workers.
- **API**: varias réplicas detrás del frontend, o `CM_API__WORKERS` procesos por contenedor.
- **Planificador**: puede haber varias réplicas para alta disponibilidad; solo una planifica y, si
  cae, otra toma el relevo en `CM_WORKER__LOCK_SECONDS` (60 s).
- Varias instalaciones pueden compartir un Redis si cada una usa su propia BBDD de Redis
  (`redis://…/1`) o su propia cola (`CM_WORKER__QUEUE`).

### Kubernetes

Las imágenes no necesitan nada específico de compose:

- Sondas del backend: `/health/live` (el proceso responde) y `/health/ready` (BBDD interna y Redis
  disponibles). Frontend: `/nginx-health`. Para el worker y el planificador,
  `python -m cuadro_mando.healthcheck --heartbeat /tmp/cuadro-mando-worker.heartbeat` (o
  `…-scheduler…`) como sonda de ejecución.
- Migraciones: un `Job` con la orden `migrate` antes de desplegar, o `CM_MIGRATE_ON_START=true` en
  la API si solo hay una réplica.
- En el frontend, `API_UPSTREAM` con el nombre completo del servicio
  (`http://api.<namespace>.svc.cluster.local:8000`): nginx no aplica los dominios de búsqueda.
- Los datasets deben estar en un volumen compartido (`ReadWriteMany`) por la API y los workers, o en
  S3.

## Copias de seguridad

Hay que copiar la **BBDD interna**, el **almacenamiento de datasets** y la **configuración** (`.env`
y la clave maestra).

**PostgreSQL** del compose:

```bash
docker compose exec -T postgres pg_dump -U cuadro_mando -Fc cuadro_mando > cuadro-mando.dump
# Restaurar (con la API, el worker y el planificador parados):
docker compose exec -T postgres pg_restore -U cuadro_mando -d cuadro_mando --clean --if-exists < cuadro-mando.dump
```

Con **Oracle**, usa las herramientas habituales (Data Pump `expdp`/`impdp` del esquema o RMAN).

**Datasets** en el volumen (su nombre lleva delante el del proyecto: `docker volume ls`):

```bash
docker run --rm -v cuadro-mando_datasets-data:/datos:ro -v "$PWD":/copia alpine \
  tar czf /copia/datasets.tgz -C /datos .
```

Los datasets se pueden regenerar ejecutando de nuevo las consultas, pero se pierden los resultados
anteriores y los datos que ya no estén en las fuentes. En S3, usa el versionado o la replicación del
bucket.

Haz las dos copias a la vez y, si puede ser, sin ejecuciones en curso (con el worker y el
planificador parados), para que la BBDD y los datasets coincidan.

## Actualización

```bash
git pull
docker compose up -d --build --wait
```

El servicio `migrate` aplica las migraciones pendientes antes de arrancar la API, el worker y el
planificador. Antes de actualizar:

1. Haz una copia de seguridad de la BBDD interna.
2. Lee las notas de la versión: alguna migración puede tardar con muchos datos (p. ej. en la
   auditoría).

Al actualizar a una versión con configuración desde la administración, `migrate` copia a la BBDD
los valores editables del `.env` (políticas, límites, retenciones…). Desde entonces se cambian en
la aplicación y esas variables del `.env` se ignoran (se avisa en el log y en *Estado del sistema*).
Se pueden quitar del `.env`: la [referencia](configuracion.md#configuración-desde-la-administración)
marca cuáles son.

Con imágenes de un registro (`IMAGE_PREFIX` y `TAG`), cambia `TAG` y ejecuta
`docker compose pull && docker compose up -d --wait`.

Para volver a la versión anterior, revierte antes las migraciones nuevas con la imagen **nueva**
(`docker compose run --rm migrate db downgrade <revisión>`, la revisión de la versión anterior se
ve con `db history`) y después despliega la imagen anterior. Si no, restaura la copia.

Órdenes de la BBDD (`docker compose run --rm migrate db <orden>`): `current` (revisión aplicada),
`history`, `upgrade`, `downgrade`, `check`, `generate-key` y `rotate-secrets`.

## Entornos corporativos: proxy y CAs propias

La aplicación puede estar detrás de un proxy, incluso uno que inspecciona el TLS, y conectarse a
servicios (LDAP, BBDD, LiteLLM, S3) con certificados de CAs internas.

### Al construir las imágenes

Define en el `.env` `HTTP_PROXY`, `HTTPS_PROXY` y `NO_PROXY`, y copia las CAs (PEM, `*.crt` o
`*.pem`) a `deploy/certs/` (no se versiona) o a otra carpeta indicada en `CA_DIR`. Sin compose:

```bash
docker build \
  --build-arg HTTP_PROXY=http://proxy:3128 --build-arg HTTPS_PROXY=http://proxy:3128 \
  --build-arg NO_PROXY=.empresa.local \
  -f deploy/docker/backend.Dockerfile -t cuadro-mando-backend .
```

- Los argumentos de proxy no quedan guardados en la imagen.
- Backend: las CAs se instalan en el almacén del sistema y uv las usa. Frontend: se añaden a las que
  usan Node y npm al construir.
- Imágenes base desde un registro interno: argumentos `PYTHON_IMAGE`, `UV_IMAGE`, `NODE_IMAGE` y
  `NGINX_IMAGE`; en compose, `POSTGRES_IMAGE`, `REDIS_IMAGE` y `ORACLE_IMAGE`.

### En ejecución

- Las CAs de la carpeta montada en `/certs` (en compose, `CERTS_DIR`, por defecto
  `./deploy/certs`) se añaden al arrancar a las del sistema. No hace falta reconstruir. Otra
  carpeta: `CM_EXTRA_CA_DIR`.
- Cada integración puede tener además su propia CA: `CM_LDAP__CA_FILE`, `CM_LLM__CA_FILE`,
  `CM_STORAGE__S3_CA_FILE` y, para las fuentes, la «CA (PEM)» de cada servidor en la aplicación.
- El proxy se toma de `HTTP_PROXY`, `HTTPS_PROXY` y `NO_PROXY`. compose añade siempre a `NO_PROXY`
  los servicios internos. El LLM y S3 pueden usar su propio proxy (`CM_LLM__PROXY`,
  `CM_STORAGE__S3_PROXY`).

## Secretos

Las contraseñas de las credenciales de las fuentes se guardan cifradas (AES-256-GCM) con la clave
maestra. Nunca salen por la API ni por la auditoría.

**Rotar la clave maestra**:

1. Genera una nueva (`openssl rand -base64 32`). Ponla en `CM_SECRETS__MASTER_KEY` y pasa la actual
   a `CM_SECRETS__PREVIOUS_KEYS`.
2. Reinicia (`docker compose up -d`). La aplicación descifra con cualquiera de las dos y cifra con la
   nueva; en *Conexiones → Credenciales* las pendientes aparecen como «Cifrada con una clave
   anterior».
3. Cifra todas de nuevo con la actual: `docker compose run --rm migrate db rotate-secrets`.
4. Quita la clave anterior de `CM_SECRETS__PREVIOUS_KEYS` y reinicia.

**Credenciales de las fuentes**: se cambian en *Conexiones → Credenciales* (la contraseña no se
vuelve a mostrar). La **cuenta de servicio de LDAP** y la **clave del LLM** se cambian en el `.env`
y requieren reiniciar.

## Diagnóstico

1. **Logs**: `docker compose logs api worker scheduler`. Al arrancar, la API deja un aviso
   `configuracion_revisable` por cada problema de configuración que detecta sin conectar
   (`docker compose logs api | grep configuracion`; en Windows, `| findstr configuracion`).
2. **¿Llegan las variables?** `docker compose exec api env`.
3. ***Administración → Estado del sistema***: comprueba a la vez la BBDD interna, el
   almacenamiento, el cifrado, Redis, los workers y el planificador, LDAP, el LLM y cada conexión,
   con pistas de qué revisar.
4. **`diag`**: lo mismo desde la línea de comandos, para cuando la aplicación no arranca o no se
   puede iniciar sesión:

   ```bash
   docker compose run --rm api diag             # todo; -v para ver todos los pasos
   docker compose run --rm api diag --only ldap --ldap-user ana --ask-password
   docker compose run --rm api diag --only database redis processes
   docker compose run --rm api diag --only sources targets   # fuentes y destinos de los envíos
   docker compose run --rm api diag --json      # para monitorización
   ```

   Sale con 0 si todo funciona (aunque haya avisos), 1 si algún apartado falla y 2 si la
   configuración no es válida.

Cada error reconocido (`TLS-CA`, `LDAP-49`, `AD-775`, `ORA-12514`, `LLM-401`…) tiene su causa y qué
revisar en [errores conocidos](errores-conocidos.md).

| Síntoma | Qué revisar |
| --- | --- |
| La API no arranca: `ValidationError` con una variable `CM_*` | El valor de esa variable (tipo, obligatoria con otra activada…); `diag` sale con 2 y dice cuál |
| `exec /usr/local/bin/entrypoint: no such file or directory` | Clon de Windows con CRLF: ver [Windows](#windows) |
| Las consultas se quedan «En cola» | No hay workers (`docker compose ps worker`) o no llegan a Redis; *Estado del sistema → Workers y planificador* |
| Las planificaciones no se lanzan | No hay planificador o su zona horaria no es la esperada (`CM_WORKER__TIMEZONE`) |
| No se pueden guardar credenciales (`secrets_not_configured`) | Falta la clave maestra |
| «No se pueden descifrar» credenciales | La clave maestra ha cambiado sin pasar la anterior a `CM_SECRETS__PREVIOUS_KEYS` |
| Certificado no válido hacia LDAP, LLM, S3 o una fuente | La CA interna en `CERTS_DIR` o en la CA de esa integración |
| Los usuarios del dominio no pueden entrar | *Usuarios → Probar LDAP* o `diag --only ldap --ldap-user …`; ver el [manual de administración](manual-administracion.md#usuarios-del-directorio-ldap) |
