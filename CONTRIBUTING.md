# Cómo contribuir

## Flujo de trabajo

1. Todo cambio parte de una **issue** con criterios de aceptación. El backlog y las fases están en
   [docs/plan.md](docs/plan.md).
2. Crea una rama desde `main` con el formato `<tipo>/<issue>-<descripcion-corta>`, por ejemplo
   `feat/13-conexiones` o `chore/1-monorepo`. Tipos: `feat`, `fix`, `chore`, `docs`, `test`, `refactor`.
3. Haz commits siguiendo [Conventional Commits](https://www.conventionalcommits.org/es/) en castellano:
   `feat(consultas): validar SQL de solo lectura`.
4. Abre un **PR** contra `main` que referencie la issue (`Closes #N`). El CI debe estar en verde.

## Definición de terminado

- Pruebas unitarias del código nuevo; de integración si toca BBDD, LDAP o Redis; E2E (Playwright) si añade un
  flujo de interfaz.
- Las migraciones de Alembic se prueban en PostgreSQL **y** Oracle.
- Lint, formato y tipos sin errores (`make check`).
- Eventos de auditoría añadidos cuando aplique.
- Documentación actualizada:
  - funcionalidad nueva, en el manual que corresponda ([usuario](docs/manual-usuario.md),
    [administración](docs/manual-administracion.md) o [despliegue](docs/manual-despliegue.md));
  - ajustes nuevos en `config.py`, con `description=`, y `make docs-config` para regenerar la
    [referencia de configuración](docs/configuracion.md);
  - errores nuevos del diagnóstico, en su catálogo, y `make docs`;
  - pantallas que cambian mucho: `make docs-capturas`.

  Cada tema se documenta en un solo sitio; los demás enlazan a él. `make check` comprueba los
  enlaces.

## Entorno local

Requisitos: [uv](https://docs.astral.sh/uv/), Node.js ≥ 22, Docker.

```bash
make install                              # dependencias de backend y frontend
uv tool install pre-commit && pre-commit install
make check                                # lint, formato, tipos y enlaces de la documentación
make test                                 # todas las pruebas (requiere Docker o Podman)
```

| Comando | Pruebas |
|---|---|
| `make test-unit` | Unitarias del backend (pytest) con cobertura |
| `make test-frontend` | Unitarias del frontend (Vitest + Testing Library) |
| `make test-integration` | Integración del backend con contenedores, BBDD interna PostgreSQL |
| `make test-integration-oracle` | Ídem con BBDD interna Oracle |
| `make test-e2e` | Pruebas de uso con Playwright |
| `make test-compose` | Stack completo en Docker + endpoints + E2E |
| `make test-proxy` | Build y ejecución tras un proxy MITM con CA autofirmada |
| `make test-crlf` | Imagen del backend construida desde un clon con finales de línea CRLF (Windows) |

| Comando | Documentación |
|---|---|
| `make docs` | Regenera la referencia de configuración y el catálogo de errores |
| `make docs-check` | Comprueba los enlaces internos de los `*.md` (también en `make check` y pre-commit) |
| `make docs-capturas` | Regenera las capturas de `docs/img` con Playwright contra un stack limpio |

## Estructura

| Carpeta | Contenido |
|---|---|
| `backend/` | API FastAPI, workers y scheduler (Python, uv) |
| `frontend/` | Interfaz web (React, TypeScript, Vite) |
| `e2e/` | Pruebas de uso con Playwright |
| `deploy/` | Dockerfiles, compose y CAs adicionales |
| `docs/` | Manuales, referencia de configuración, API, arquitectura y plan ([índice](docs/README.md)) |
| `tools/` | Utilidades del repositorio (comprobador de enlaces) |
