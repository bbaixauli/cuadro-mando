# Despliegue

Instalación, producción, copias de seguridad, actualización, entornos corporativos y diagnóstico:
**[manual de despliegue](../docs/manual-despliegue.md)**. Aquí queda lo propio del desarrollo: las imágenes,
sus órdenes y las pruebas del despliegue.

## Imágenes

| Imagen | Dockerfile | Contenido |
|---|---|---|
| `cuadro-mando-backend` | [docker/backend.Dockerfile](docker/backend.Dockerfile) | API (`api`), workers (`worker`), planificador (`scheduler`), migraciones (`migrate`) y CLIs (`db …`, `diag …`) |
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
| `worker` | Ejecuta las consultas (Dramatiq) |
| `scheduler` | Lanza las planificaciones y las tareas periódicas |
| `migrate` | Aplica las migraciones pendientes y termina |
| `db <args>` | CLI `cuadro-mando-db` (`current`, `downgrade -1`, `check`…) |
| `diag <args>` | CLI `cuadro-mando-diag`: diagnóstico de la configuración y las integraciones ([manual](../docs/manual-despliegue.md#diagnóstico)) |
| cualquier otra | Se ejecuta tal cual (p. ej. `python -c …`) |

La configuración se hace con variables `CM_*`: todas, con ejemplos por escenario (Active Directory,
LLM, Oracle, S3, proxy, producción), en la [referencia de configuración](../docs/configuracion.md).

## docker compose

[compose.yaml](../compose.yaml), en la raíz, levanta el stack completo (PostgreSQL, Redis, migraciones,
API, worker, planificador y frontend); con [compose.oracle.yaml](../compose.oracle.yaml), la BBDD interna
en Oracle. Atajos: `make up`, `make up-oracle`, `make down`. Ver el
[manual de despliegue](../docs/manual-despliegue.md#instalación).

## Pruebas del despliegue

`make test-proxy` ([tests/prueba-proxy-ca.sh](tests/prueba-proxy-ca.sh)) hace lo siguiente:

1. Arranca **mitmproxy**, que intercepta todo el TLS con su CA autofirmada.
2. Construye ambas imágenes a través de él y comprueba que PyPI y npm pasaron por el proxy.
3. Verifica que una imagen sin la CA rechaza la conexión, que funciona al montar la CA en `/certs` (en solo
   lectura) y que funciona si la CA se incluyó en el build.

Necesita `--network host` en el build. Con buildx sobre Podman, que no lo permite, usa
`CONTAINER_CLI=podman make test-proxy`.

`make test-crlf` ([tests/prueba-crlf.sh](tests/prueba-crlf.sh)) construye la imagen del backend con
todos los ficheros en CRLF (como un clon de Windows) y comprueba que arranca.

`make test-compose` ([tests/prueba-compose.sh](tests/prueba-compose.sh)) levanta el stack completo,
comprueba los endpoints, lanza las pruebas E2E contra él y lo para (`make test-compose-oracle` con Oracle).
Incluye un directorio OpenLDAP de ejemplo ([tests/compose.ldap.yaml](tests/compose.ldap.yaml)) para
las pruebas de login con LDAP; también sirve para probar LDAP en local:

```bash
docker compose -f compose.yaml -f deploy/tests/compose.ldap.yaml up -d --build --wait
# usuarios: ana / ana-pass, luis / luis-pass, marta / marta-pass
```

## Notas

- Podman (buildah) genera imágenes OCI y descarta `HEALTHCHECK`; por eso los healthchecks también están en
  `compose.yaml`. En Kubernetes usa sondas sobre `/health/live` y `/health/ready` (backend) y
  `/nginx-health` (frontend).
- Imágenes base configurables (`PYTHON_IMAGE`, `UV_IMAGE`, `NODE_IMAGE`, `NGINX_IMAGE` como build args;
  `POSTGRES_IMAGE`, `REDIS_IMAGE`, `ORACLE_IMAGE` en compose) para usar registros o espejos internos.
