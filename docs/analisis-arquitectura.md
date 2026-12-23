# Análisis y arquitectura

## 1. Visión

Plataforma web para conectar a BBDD corporativas (y en el futuro a servicios REST), definir consultas SQL
gobernadas por roles, ejecutarlas de forma planificada para no cargar los sistemas fuente, y explotar los
resultados en cuadros de mando, descargas (CSV/Excel/JSON) y una API.

### Principios

1. **No cargar los sistemas fuente.** Por defecto una consulta se ejecuta según planificación y su resultado
   se guarda como *snapshot*. Todo filtrado, agrupación, visualización y descarga se sirve desde el snapshot.
   La ejecución bajo demanda contra la fuente es una opción explícita por consulta.
2. **Seguridad en el servidor.** Los filtros por rol (seguridad a nivel de fila) y las restricciones de
   agrupación se aplican siempre en el backend, nunca en el navegador.
3. **Portabilidad de la BBDD interna.** El modelo de metadatos funciona igual en Oracle 19c+ y PostgreSQL.
4. **Preparada para entornos corporativos.** Proxy HTTP(S), CAs propias o autofirmadas, LDAP/AD y
   ejecución en contenedores sin acceso a Internet.

## 2. Conceptos del dominio

| Concepto | Descripción |
|---|---|
| **Servidor de BBDD** | Motor + host/puerto/servicio (Oracle, PostgreSQL, MariaDB/MySQL). Opciones TLS. |
| **Credencial** | Usuario/contraseña (cifrada) reutilizable en **varios** servidores. |
| **Conexión** | Servidor + credencial + esquema por defecto. Es lo que usa una consulta. Cubre el requisito «esquemas y usuarios con acceso a más de una BBDD». |
| **Consulta** | SQL (solo lectura) sobre una conexión, con parámetros, planificación, modo de ejecución, reglas de seguridad y permisos. |
| **Parámetro de origen** | Variable enlazada en el SQL (`:fecha_desde`). Se fija en la planificación o en la ejecución bajo demanda. |
| **Snapshot** | Resultado materializado de una ejecución (Parquet). Base de la retención Abuelo‑Padre‑Hijo futura. |
| **Dataset** | Abstracción común sobre la que trabajan cuadros de mando, descargas y API: snapshot de una consulta, tabla interna o tabla cargada por API. |
| **Tabla interna** | Tabla mantenida desde la aplicación (catálogos, mapeos usuario→centro, festivos…). Sirve para filtros y para reglas de seguridad. |
| **Tabla cargada** | Dataset alimentado vía API (CSV/Excel/JSON), modo reemplazar o añadir. |
| **Regla de fila** | Filtro obligatorio por rol/usuario: `columna IN (valores)` donde los valores salen de un atributo LDAP, de una tabla interna o son fijos. |
| **Regla de agregación** | Por rol: columnas por las que se permite agrupar / nivel mínimo de agregación (p. ej. un rol solo ve totales por provincia). |
| **Cuadro de mando** | Rejilla de componentes (KPI, línea, barras, tarta, tabla, tabla dinámica, …) sobre datasets, con filtros globales que afectan a varios componentes. |
| **Rol** | Agrupa permisos. Se asigna a usuarios locales o se mapea desde grupos LDAP. |

## 3. Requisitos funcionales (resumen y alcance)

| # | Área | MVP | Futuro |
|---|---|---|---|
| F1 | Conexiones Oracle / PostgreSQL / MariaDB‑MySQL, credenciales compartidas, test de conexión, explorador de esquema | ✔ | REST (CSV/Excel/JSON) |
| F2 | Consultas SQL, parámetros, vista previa, planificación (por defecto) y bajo demanda (configurable) | ✔ | Versionado GFS, cruce entre fuentes, consultas REST |
| F3 | Filtros y agrupación por parámetros y por rol | ✔ | |
| F4 | Tablas internas (CRUD, importación) | ✔ | |
| F5 | Editor gráfico de cuadros de mando | ✔ | |
| F6 | Visor con filtros globales (intervalos de tiempo, selección múltiple, …) | ✔ | |
| F7 | Descarga CSV / Excel / JSON | ✔ | |
| F8 | API: descarga y carga de tablas; tokens de API | ✔ | |
| F9 | Usuarios LDAP/AD + locales, roles y permisos | ✔ | OIDC/SAML |
| F10 | Auditoría + cuadro de mando de uso | ✔ | |
| F11 | LLM vía LiteLLM: ayuda a consultas, a cuadros de mando y análisis de datos | Mejora | |

### Requisitos no funcionales

- BBDD interna: **Oracle ≥ 19c o PostgreSQL**, con migraciones únicas para ambas.
- Contenedores Docker; funcionamiento detrás de proxy y con CAs no comunes (build y runtime).
- Escalado horizontal de la API; workers independientes para ejecuciones y exportaciones pesadas.
- Credenciales de fuentes cifradas en reposo.
- Interfaz en castellano (preparada para i18n).
- Pruebas unitarias, de integración y E2E (Playwright) en CI.

## 4. Arquitectura propuesta

```
                ┌──────────────┐
 Navegador ───▶ │  Frontend    │  React + TS (servido como estático)
                └──────┬───────┘
                       │ REST /api/v1 (OpenAPI)
                ┌──────▼───────┐      ┌───────────────┐
 Clientes API ─▶│  API         │─────▶│ BBDD interna  │ Oracle 19c+ / PostgreSQL
                │  FastAPI     │      │ (metadatos,   │
                └──┬────────┬──┘      │  auditoría)   │
                   │        │         └───────────────┘
          encola   │        │ lee snapshots (DuckDB)
                ┌──▼─────┐  │         ┌───────────────┐
                │ Redis  │  └────────▶│ Almacén de    │ Parquet en volumen
                └──┬─────┘            │ datasets      │ (S3 compatible opcional)
                   │                  └───────▲───────┘
            ┌──────▼──────┐ escribe snapshots │
            │  Workers    │───────────────────┘
            │ + Scheduler │──▶ Fuentes: Oracle / PostgreSQL / MariaDB / (REST)
            └─────────────┘──▶ LDAP/AD, LiteLLM (vía proxy/CA)
```

### 4.1 Stack

| Capa | Elección | Motivo |
|---|---|---|
| Backend | **Python 3.13 + FastAPI**, Pydantic v2 | OpenAPI automática, async, ecosistema de datos |
| ORM / migraciones | **SQLAlchemy 2 (síncrono) + Alembic** | Dialectos Oracle y PostgreSQL maduros; mismo código en API y workers |
| Drivers fuente | `oracledb` (modo *thin*, sin Instant Client), `psycopg` 3, `PyMySQL`/`mysqlclient` | Sin dependencias nativas pesadas en Docker |
| Motor de snapshots | **Parquet + DuckDB** | Filtrar/agrupar/paginar sin tocar la fuente; base para cruce de fuentes y GFS |
| Cola / planificación | **Redis + Dramatiq** (workers) + **APScheduler** (proceso scheduler único con lock) | Simple, escalable, reintentos |
| Validación SQL | `sqlglot` | Asegurar solo `SELECT`/`WITH`, extraer parámetros, ayuda al LLM |
| LDAP | `ldap3` | LDAPS/StartTLS con CA propia, mapeo grupo→rol |
| Exportaciones | CSV/JSON en *streaming*, Excel con `xlsxwriter` (`constant_memory`) | Ficheros grandes sin agotar memoria |
| LLM | Cliente OpenAI‑compatible contra **LiteLLM proxy** (`httpx`) | Independiente del modelo |
| Frontend | **React + TypeScript + Vite**, Mantine, TanStack Query/Table, **Apache ECharts**, **react-grid-layout**, CodeMirror (SQL) | Editor de rejilla y gráficos ricos |
| Pruebas | pytest + **testcontainers** (PG, MariaDB, Oracle Free, OpenLDAP, Redis); Vitest + Testing Library; **Playwright** | Requisito del proyecto |
| CI | GitHub Actions | |

> Alternativa considerada: Java/Spring Boot. Se descarta para el MVP por mayor coste de desarrollo en la capa
> de datos/LLM; FastAPI + DuckDB cubre mejor el procesamiento de snapshots.

### 4.2 Flujo de una consulta

1. El usuario define SQL + conexión + parámetros. `sqlglot` valida que es de solo lectura.
2. **Vista previa**: ejecución contra la fuente con `LIMIT`/`FETCH FIRST` y *timeout* (requiere permiso).
3. **Planificada** (cron): el scheduler encola → un worker ejecuta con *fetch* por lotes → Parquet →
   registra el snapshot (filas, duración, hash del SQL, estado). Retención configurable (último N; GFS futuro).
4. **Bajo demanda** (si la consulta lo permite y el rol tiene permiso): igual, pero disparada por el usuario
   y con limitación de frecuencia por consulta (*rate limit*) para proteger la fuente.
5. **Consumo**: el servicio de datasets compone sobre DuckDB `SELECT … FROM snapshot` aplicando
   **(a)** reglas de fila del usuario, **(b)** filtros del cuadro de mando/URL, **(c)** agrupación permitida,
   **(d)** paginación/orden. Todos los valores van como parámetros enlazados, nunca concatenados.

### 4.3 Seguridad

- **Autenticación**: LDAP/AD (bind directo o búsqueda+bind) y usuarios locales (hash Argon2). Sesión con
  cookie httpOnly + CSRF para la web; **tokens de API** (personales o de cuenta de servicio) para integraciones.
- **Autorización**: RBAC. Permisos de administración globales (gestionar conexiones, usuarios, auditoría…)
  y permisos por objeto (ver/editar/ejecutar/descargar) sobre consultas, datasets y cuadros de mando.
- **Seguridad de fila**: reglas por dataset con origen del valor: atributo de usuario (LDAP `department`, …),
  tabla interna de mapeo, o valor fijo. Sin regla aplicable ⇒ sin filas (deny by default), salvo rol con
  exención explícita.
- **Secretos**: contraseñas de fuentes cifradas con AES‑GCM y clave maestra por variable/secreto Docker;
  nunca se devuelven por la API. Gancho para Vault en el futuro.
- **Fuentes**: se recomienda usuario de BBDD de solo lectura; además validación SQL, *timeout* y límite de filas.

### 4.4 BBDD interna portable (Oracle 19c / PostgreSQL)

- Solo tipos portables vía SQLAlchemy: claves `BIGINT` con `Identity`, `Boolean` (emulado `NUMBER(1)` en 19c),
  `JSON` mediante `TypeDecorator` sobre `CLOB`/`TEXT` (19c no tiene tipo JSON nativo),
  `TIMESTAMP WITH TIME ZONE` en UTC.
- Nombres de identificadores ≤ 30 caracteres y en minúsculas sin comillas (compatibilidad máxima).
- El dialecto de Oracle se fija en modo compatible 19c aunque el servidor sea más moderno. Detalle y reglas:
  [bbdd-interna.md](bbdd-interna.md).
- Cuidado con `''` = `NULL` en Oracle: no usar cadena vacía con significado.
- Paginación y *upserts* a través del ORM, sin SQL específico.
- Las migraciones de Alembic se prueban en CI contra ambos motores.
  En CI se usa `gvenzl/oracle-free` (23ai) restringido a funcionalidades de 19c; job manual opcional con 19c.

### 4.5 Proxy y CAs no comunes

- **Runtime**: el *entrypoint* añade los certificados montados en `/certs/*.crt` al almacén del sistema
  (`update-ca-certificates`) y exporta `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`.
- `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` respetados por todos los clientes HTTP (`httpx` con `trust_env`).
- Por conector, opción de CA específica: LDAPS (`ldap3.Tls(ca_certs_file)`), Oracle TLS (`ssl_context`),
  PostgreSQL (`sslrootcert`), MariaDB (`ssl_ca`), LiteLLM/REST (`verify=`).
  Opción «no verificar» disponible pero marcada y auditada.
- **Build**: `ARG HTTP_PROXY/HTTPS_PROXY/NO_PROXY`, CA extra en etapa de build para `pip` (`PIP_CERT`)
  y `npm` (`NODE_EXTRA_CA_CERTS`, `npm config set cafile`).
- Prueba E2E con un proxy MITM (mitmproxy) con CA autofirmada para verificar todo el camino.

### 4.6 Auditoría y uso

- Tabla `audit_event` (append‑only): usuario, acción, objeto, resultado, IP, user‑agent, duración, detalle JSON.
  Eventos: login/logout/fallos, ver cuadro de mando, ejecutar consulta, descargar, llamadas API, cambios de
  administración, uso del LLM.
- Retención/purga configurable.
- **Cuadro de mando de uso** construido con la propia aplicación: la auditoría se expone como dataset del
  sistema (dogfooding) y se entrega un cuadro de mando predefinido.

### 4.7 LLM (LiteLLM)

- **Ayuda a consultas**: texto → SQL con el esquema introspectado (tablas/columnas seleccionadas) como
  contexto; el resultado se valida con `sqlglot` y se muestra para revisión, nunca se ejecuta solo.
- **Ayuda a cuadros de mando**: el modelo propone una especificación JSON del cuadro de mando que se valida
  contra el esquema de la aplicación antes de mostrarse en el editor.
- **Análisis de datos**: se envían agregados o muestras acotadas del dataset (respetando la seguridad del
  usuario). Flag por dataset «permitir envío a LLM» y límite de filas/columnas; enmascarado opcional.
- Todo el uso queda auditado (modelo, tokens, usuario).

## 5. Riesgos y decisiones abiertas

| Riesgo / decisión | Mitigación / propuesta |
|---|---|
| Oracle 19c no disponible como imagen ligera para CI | Oracle Free 23ai + reglas de compatibilidad; job manual con 19c |
| Snapshots grandes | Parquet comprimido, *fetch* por lotes, límite de filas por consulta, retención |
| Seguridad de fila mal configurada | Deny by default, vista «ver como usuario» para administradores, tests específicos |
| Carga sobre fuentes con bajo demanda | Desactivado por defecto, *rate limit*, *timeout*, cola con concurrencia por conexión |
| Fuga de datos al LLM | Opt‑in por dataset, solo agregados/muestras, auditoría |
| Almacén de snapshots con varias réplicas | Volumen compartido o S3 compatible (MinIO) |
