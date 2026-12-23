# Despliegue

## Imágenes

| Imagen | Dockerfile | Contenido |
|---|---|---|
| `cuadro-mando-backend` | [docker/backend.Dockerfile](docker/backend.Dockerfile) | API (`api`), migraciones (`migrate`), CLI de BBDD (`db …`). En el futuro, workers y scheduler |
| `cuadro-mando-frontend` | [docker/frontend.Dockerfile](docker/frontend.Dockerfile) | SPA servida por nginx sin privilegios (puerto 8080), que hace de proxy de `/api` y `/health` hacia `API_UPSTREAM` (por defecto `http://api:8000`). El nombre se resuelve con los DNS del contenedor en cada petición; en Kubernetes usa el nombre completo del servicio (`http://api.<namespace>.svc.cluster.local:8000`), porque nginx no aplica los dominios de búsqueda |

Ambas se construyen desde la **raíz del repositorio** y se ejecutan sin root (UID 10001 en el backend), con
healthcheck. El backend funciona con sistema de ficheros de solo lectura si se le da un `tmpfs` en `/tmp`.

```bash
docker build -f deploy/docker/backend.Dockerfile -t cuadro-mando-backend .
docker build -f deploy/docker/frontend.Dockerfile -t cuadro-mando-frontend .
```

### Órdenes del backend

| Orden | Acción |
|---|---|
| `api` (por defecto) | Arranca la API. Con `CM_MIGRATE_ON_START=true` aplica antes las migraciones |
| `migrate` | Aplica las migraciones pendientes y termina |
| `db <args>` | CLI `cuadro-mando-db` (`current`, `downgrade -1`, `check`…) |
| `diag <args>` | CLI `cuadro-mando-diag`: diagnóstico de la configuración y las integraciones (ver abajo) |
| cualquier otra | Se ejecuta tal cual (p. ej. `python -c …`) |

La configuración se hace con variables `CM_*`: todas, con ejemplos por escenario (Active Directory,
LLM, Oracle, S3, proxy, producción), en la [referencia de configuración](../docs/configuracion.md).

## docker compose

[compose.yaml](../compose.yaml), en la raíz, levanta PostgreSQL, Redis, migraciones, API y frontend:

```bash
cp .env.example .env            # opcional
docker compose up -d --build --wait
# → http://localhost:8080   (API también en 127.0.0.1:8000)

# BBDD interna Oracle (Oracle Free; el dialecto funciona en modo compatible 19c)
docker compose -f compose.yaml -f compose.oracle.yaml up -d --build --wait
```

Las variables `CM_*` del `.env` (LDAP, LLM, auditoría…) llegan a los servicios del backend
(`env_file`). Lo que `compose.yaml` fija en `environment` tiene prioridad. Para usar otro fichero,
indica `CM_ENV_FILE=ruta`. Para comprobar que llegan: `docker compose exec api env`.

Con Podman: `export DOCKER_HOST=unix:///run/user/$UID/podman/podman.sock` y los mismos comandos.
Atajos: `make up`, `make up-oracle`, `make down`.

## Windows

El repositorio fuerza finales de línea LF (`.gitattributes`), y la imagen del backend quita los
`\r` del entrypoint al construirse. Así, un clon con `core.autocrlf=true` (lo habitual en Git
para Windows) ya no falla con `exec /usr/local/bin/entrypoint: no such file or directory`.

En un clon anterior a este cambio basta con reconstruir la imagen (`docker compose up -d --build`).
Para dejar además los ficheros en LF (sin cambios locales pendientes):

```powershell
git pull
git rm -r --cached .
git reset --hard
```

`make test-crlf` (también en CI) construye la imagen con todos los ficheros en CRLF y comprueba
que arranca.

## Entornos corporativos: proxy y CAs propias

La aplicación puede estar detrás de un proxy, incluso uno que inspecciona el tráfico TLS, y conectarse a
servicios (LDAP, BBDD, LiteLLM, REST) con certificados de CAs internas o autofirmadas.

### Al construir las imágenes

```bash
docker build \
  --build-arg HTTP_PROXY=http://proxy:3128 --build-arg HTTPS_PROXY=http://proxy:3128 \
  --build-arg NO_PROXY=.empresa.local \
  -f deploy/docker/backend.Dockerfile -t cuadro-mando-backend .
```

- Los argumentos de proxy no quedan guardados en la imagen (son argumentos predefinidos de Docker).
- **CAs adicionales**: copia los certificados (PEM, `*.crt` o `*.pem`) a [certs/](certs/), que no se versiona,
  o indica otra carpeta del contexto con `--build-arg CA_DIR=…`.
  - Backend: se instalan en el almacén del sistema de la imagen y uv las usa (`UV_SYSTEM_CERTS`).
  - Frontend: se añaden al bundle que usan Node y npm (`NODE_EXTRA_CA_CERTS`) en la etapa de build.
- Con compose: define `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` y `CA_DIR` en `.env`.

### En ejecución

- Monta una carpeta con las CAs en **`/certs`** del backend (en compose, `CERTS_DIR`, por defecto
  `./deploy/certs`). Al arrancar se combinan con las del sistema en un bundle en `/tmp` y se exportan
  `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` y `CURL_CA_BUNDLE`. No hace falta root ni reconstruir la imagen.
  También puedes dar otra carpeta con `CM_EXTRA_CA_DIR`.
- El proxy se configura con `HTTP_PROXY`, `HTTPS_PROXY` y `NO_PROXY`. En compose los servicios internos
  (`postgres`, `redis`, `oracle`, `api`…) se añaden siempre a `NO_PROXY`.
- Cada conector (LDAP, BBDD, LiteLLM, REST) podrá además indicar su propia CA (issues #10, #14, #34, #38).

### Prueba automatizada

`make test-proxy` ([tests/prueba-proxy-ca.sh](tests/prueba-proxy-ca.sh)) hace lo siguiente:

1. Arranca **mitmproxy**, que intercepta todo el TLS con su CA autofirmada.
2. Construye ambas imágenes a través de él y comprueba que PyPI y npm pasaron por el proxy.
3. Verifica que una imagen sin la CA rechaza la conexión, que funciona al montar la CA en `/certs` (en solo
   lectura) y que funciona si la CA se incluyó en el build.

Necesita `--network host` en el build. Con buildx sobre Podman, que no lo permite, usa
`CONTAINER_CLI=podman make test-proxy`.

`make test-compose` ([tests/prueba-compose.sh](tests/prueba-compose.sh)) levanta el stack completo,
comprueba los endpoints, lanza las pruebas E2E contra él y lo para (`make test-compose-oracle` con Oracle).
Incluye un directorio OpenLDAP de ejemplo ([tests/compose.ldap.yaml](tests/compose.ldap.yaml)) para
las pruebas de login con LDAP; también sirve para probar LDAP en local:

```bash
docker compose -f compose.yaml -f deploy/tests/compose.ldap.yaml up -d --build --wait
# usuarios: ana / ana-pass, luis / luis-pass, marta / marta-pass
```

## Diagnóstico de problemas

1. **Logs del arranque**: la API revisa la configuración al arrancar y deja un aviso
   `configuracion_revisable` por cada problema (CA que no está montada, URL del LLM con `/v1`,
   contraseñas LDAP sin cifrar, sin clave maestra…): `docker compose logs api | grep configuracion`
   (en Windows, `| findstr configuracion`).
2. **Administración → Estado del sistema**: comprueba todo a la vez (BBDD interna, almacenamiento,
   cifrado, Redis, workers, planificador, LDAP, LLM y cada conexión) con pistas de qué revisar.
3. **`diag`** (`cuadro-mando-diag`): lo mismo desde la línea de comandos, para cuando la aplicación no arranca
   o no se puede iniciar sesión:

   ```bash
   docker compose run --rm api diag             # todo; -v para ver todos los pasos
   docker compose run --rm api diag --only ldap --ldap-user ana --ask-password
   docker compose run --rm api diag --only database redis processes
   docker compose run --rm api diag --json      # para monitorización
   ```

   Sale con 0 si todo funciona (aunque haya avisos), 1 si algún apartado falla y 2 si la
   configuración no es válida (con la variable `CM_*` que falla).

Los códigos de error (`TLS-CA`, `LDAP-49`, `AD-775`, `LLM-401`…) y qué revisar en cada caso están en
[docs/errores-conocidos.md](../docs/errores-conocidos.md).

## Notas

- Podman (buildah) genera imágenes OCI y descarta `HEALTHCHECK`; por eso los healthchecks también están en
  `compose.yaml`. En Kubernetes usa sondas sobre `/health/live` y `/health/ready` (backend) y
  `/nginx-health` (frontend).
- Imágenes base configurables (`PYTHON_IMAGE`, `UV_IMAGE`, `NODE_IMAGE`, `NGINX_IMAGE` como build args;
  `POSTGRES_IMAGE`, `REDIS_IMAGE`, `ORACLE_IMAGE` en compose) para usar registros o espejos internos.
