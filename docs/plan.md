# Plan de proyecto

Gestión en GitHub: un **milestone** por fase, **issues** por funcionalidad (épica → tareas) y un **PR por issue**
(o grupo pequeño de issues) con pruebas incluidas. Rama `main` protegida; CI obligatorio para fusionar.

## Etiquetas

`tipo:feature`, `tipo:bug`, `tipo:infra`, `tipo:docs`, `tipo:test` ·
`area:backend`, `area:frontend`, `area:seguridad`, `area:datos`, `area:llm`, `area:devops` ·
`prio:alta`, `prio:media`, `prio:baja` · `futuro`

## Definición de terminado (cada PR)

- Tests unitarios del código nuevo; integración si toca BBDD/LDAP/Redis; E2E Playwright si añade flujo de UI.
- Migración Alembic probada en PostgreSQL **y** Oracle.
- Lint/format (ruff, mypy, oxlint, prettier) y CI en verde.
- Eventos de auditoría añadidos cuando aplique.
- Documentación actualizada (OpenAPI, `docs/`; ver [índice de la documentación](README.md)).

## Estado

Este documento es el plan inicial; el seguimiento vivo está en las issues y milestones de GitHub.
A diciembre de 2026:

- **M0–M7 terminadas**: todas las issues #1–#37 cerradas.
- **Trabajo posterior cerrado**: política de envío de datos al LLM (#81), arreglos de despliegue en
  Windows y del paso de variables del `.env` (#83, #85), errores completos de la fuente (#88), Oracle
  por SID (#90), diagnóstico de integraciones externas (#92), ejecución con parámetros desde la
  cabecera de la consulta (#95), documentación (#87) y volumen de datasets del planificador
  (#105).
- **#100 hecha**: envío de los resultados planificados a otros sistemas (correo, carpeta de red,
  FTP/SFTP y REST, con historial, reenvío y destinos en *Estado del sistema*;
  [plan](plan-envios.md)).
- **#121 hecha**: página de inicio útil (favoritos, usados recientemente, planificadas, estado
  compacto con permiso propio, destacados por rol y bienvenida; [plan](plan-inicio.md)).
- **#98 hecha**: configuración desde la administración ([plan](plan-administracion.md)):
  políticas, límites, LDAP y LLM editables en *Administración → Configuración*, sin reiniciar, con
  secretos cifrados, pruebas con los valores del formulario y modelos del servidor LLM.
- **#96 hecha**: estilos configurables ([plan](plan-estilos.md)): revisión de estilos frente al
  manual con axe-core en E2E, apariencia en el servidor y su pantalla en *Administración →
  Apariencia*.
- **Futuro**: #39 hecha (versiones de las consultas con diferencias y restauración, retención
  Abuelo‑Padre‑Hijo de los resultados y consulta de resultados anteriores). #40 hecha (datasets
  combinados: cruces de consultas y tablas internas que DuckDB hace al consultar, con la seguridad
  de cada componente, y su pantalla de definición). #38 hecha (fuentes REST con autenticación,
  paginación, mapeo de JSON, CSV o Excel a tabla, proxy y CA por fuente, con su alta en
  *Conexiones* y el editor de peticiones). #41 en análisis: inicio de sesión único con OIDC como
  alternativa a LDAP ([plan](plan-sso.md)).

## Fases y backlog

### M0 · Fundaciones
1. (#1) Estructura del monorepo (`backend/`, `frontend/`, `e2e/`, `deploy/`), herramientas de calidad (ruff, mypy, eslint, prettier, pre-commit).
2. (#2) Backend base FastAPI: configuración por entorno, logging estructurado, healthchecks, OpenAPI.
3. (#3) BBDD interna con SQLAlchemy + Alembic portable PostgreSQL/Oracle 19c (tipos portables, JSON sobre CLOB).
4. (#4) Frontend base React + TS + Vite: layout, enrutado, cliente API generado desde OpenAPI, i18n es.
5. (#5) Dockerfiles multi‑etapa y `docker compose` (api, worker, scheduler, frontend, redis, postgres) con soporte de **proxy y CAs propias** en build y runtime.
6. (#6) Infraestructura de pruebas: pytest + testcontainers (PG, Oracle Free, MariaDB, Redis), Vitest, Playwright.
7. (#7) CI GitHub Actions: lint, unit, integración (matriz BBDD interna PG/Oracle), E2E, build de imágenes.

### M1 · Autenticación y usuarios
8. (#8) Usuarios locales (Argon2), login/logout, sesión con cookie + CSRF.
9. (#9) Roles y permisos (RBAC): modelo, permisos globales y por objeto, UI de administración.
10. (#10) Autenticación LDAP/AD con LDAPS/StartTLS y CA propia; mapeo grupos→roles; atributos de usuario sincronizados.
11. (#11) Tokens de API (personales y cuentas de servicio).
12. (#12) Auditoría: modelo `audit_event`, middleware y registro de eventos de autenticación/administración.

### M2 · Conexiones y consultas
13. (#13) Servidores de BBDD, credenciales compartidas (cifradas) y conexiones; test de conexión.
14. (#14) Conectores Oracle, PostgreSQL y MariaDB/MySQL (TLS, CA, *timeout*, *fetch* por lotes) con tests de integración.
15. (#15) Explorador de esquemas (tablas/columnas) con caché.
16. (#16) Definición de consultas: editor SQL (CodeMirror), validación solo lectura (sqlglot), parámetros de origen, vista previa limitada.
17. (#17) Almacén de datasets: snapshots Parquet + capa de consulta DuckDB (filtros, orden, paginación, agregaciones).
18. (#18) Ejecución planificada (scheduler + workers Dramatiq/Redis), historial de ejecuciones, retención simple.
19. (#19) Ejecución bajo demanda configurable por consulta, con *rate limit* y concurrencia por conexión.
20. (#20) Descargas CSV / Excel / JSON en streaming desde datasets (UI).

### M3 · Seguridad de datos
21. (#21) Reglas de fila por dataset (atributo de usuario, tabla interna o valor fijo; deny by default).
22. (#22) Reglas de agregación por rol (columnas agrupables, nivel mínimo).
23. (#23) «Ver como usuario» para administradores y tests de seguridad de datos.

### M4 · Tablas internas y API de datos
24. (#24) Tablas internas: definición de columnas, CRUD en UI, importación CSV/Excel.
25. (#25) API de descarga CSV/Excel/JSON con filtros (tokens de API, auditoría).
26. (#26) API de carga de tablas (CSV/Excel/JSON; reemplazar/añadir; validación de esquema).

### M5 · Cuadros de mando
27. (#27) Modelo y API de cuadros de mando (especificación JSON versionada, permisos).
28. (#28) Editor gráfico: rejilla arrastrable, configuración de componentes.
29. (#29) Componentes: KPI, línea, barras, área, tarta/donut, tabla, tabla dinámica, texto/markdown.
30. (#30) Filtros globales: intervalo de fechas (con atajos), selección múltiple de valores, numérico; vinculación a varios componentes.
31. (#31) Visor: filtros en URL, refresco, exportación de datos por componente, modo pantalla completa.

### M6 · Uso de la aplicación
32. (#32) Auditoría completa (vistas, ejecuciones, descargas, API) y purga configurable.
33. (#33) Dataset del sistema de auditoría + cuadro de mando de uso predefinido.

### M7 · Mejoras LLM (LiteLLM)
34. (#34) Cliente LiteLLM (proxy/CA, configuración de modelos, auditoría de tokens).
35. (#35) Asistente de consultas (texto → SQL con contexto de esquema).
36. (#36) Asistente de cuadros de mando (propuesta de especificación validada).
37. (#37) Análisis de datos de consulta/cuadro de mando (opt‑in por dataset, muestras/agregados).

### Futuro (`futuro`)
38. (#38) Fuentes REST (CSV/Excel/JSON), autenticación y paginación.
39. (#39) Versionado de consultas y snapshots con retención Abuelo‑Padre‑Hijo.
40. (#40) Cruce de datasets de distintas fuentes (joins en DuckDB).
41. (#41) SSO OIDC/SAML.

## Orden recomendado

M0 → M1 → M2 → M3 → M4 → M5 → M6 → M7. M4 y M5 pueden solaparse cuando M3 esté terminado.
El primer hito usable (consulta planificada + descarga + cuadro de mando simple) se alcanza al cerrar M2 + parte de M5.
