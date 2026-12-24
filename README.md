# cuadro-mando

Aplicación web de cuadros de mando y explotación de información. Conecta con bases de datos Oracle,
PostgreSQL y MariaDB/MySQL, ejecuta consultas SQL gobernadas por roles y presenta los resultados en
cuadros de mando con filtros, descargas y una API.

![Cuadro de mando con indicadores, gráficos y filtros](docs/img/cuadro.png)

## Qué permite

- **Consultas SQL de solo lectura** con parámetros, vista previa, explorador de esquemas y
  ejecución planificada o bajo demanda. El resultado se guarda y los cuadros no cargan la fuente.
- **Fuentes REST** (JSON, CSV o Excel) con autenticación, paginación, proxy y CA propios, como una
  conexión más.
- **Cuadros de mando** con indicadores, gráficos, tablas dinámicas y filtros comunes, editados en
  una rejilla, con borrador y publicación.
- **Tablas internas** mantenidas desde la aplicación o cargadas por API (catálogos, objetivos,
  mapeos…).
- **Datos combinados**: cruces de consultas y tablas internas de fuentes distintas, sin copiarlos,
  con la seguridad de cada uno.
- **Seguridad**: usuarios locales o del directorio (LDAP / Active Directory), roles y permisos por
  objeto, seguridad de fila y agregación obligatoria, auditoría de todo.
- **Descargas** CSV, Excel y JSON, y una **API** con tokens para integraciones.
- **Envíos** del resultado de las consultas planificadas por correo (con enlace de descarga para
  los ficheros grandes y dominios permitidos), a carpetas de red, a servidores FTP y SFTP y a
  servicios REST, con historial y reenvío.
- **LLM opcional** (a través de LiteLLM, también con modelos locales): asistentes de consultas y de
  cuadros y análisis de datos, con control de qué se envía.
- **Diagnóstico** de cada integración (BBDD, LDAP, LLM…) con errores explicados.
- **Apariencia configurable** (nombre, logotipos, colores, tipografía, pie) con comprobación de
  contraste WCAG 2.1 AA; la interfaz se revisa con axe-core en las pruebas.
- **Configuración desde la administración**: políticas, límites, LDAP, LLM y correo se cambian
  sin reiniciar, con prueba previa de LDAP, del LLM y del correo.

## Arranque rápido

Requisitos: Docker con Docker Compose ≥ 2.24 (o Podman).

```bash
git clone <repositorio> cuadro-mando
cd cuadro-mando
cp .env.example .env          # opcional: configuración (LDAP, LLM, clave maestra…)
docker compose up -d --build --wait
```

En Windows, las mismas órdenes en PowerShell con Docker Desktop (y `copy` en lugar de `cp`).

Abre <http://localhost:8080> y entra con `admin` / `Cambiar-Esta-Clave-1`: la aplicación pide
cambiar la contraseña. Para empezar, da de alta una conexión en *Administración → Conexiones* (ver
[primeros pasos](docs/manual-administracion.md#primeros-pasos)).

Para producción (HTTPS, clave maestra, copias de seguridad…), sigue el
[manual de despliegue](docs/manual-despliegue.md#producción).

## Documentación

| Para | Documento |
| --- | --- |
| Quien usa la aplicación | [Manual de usuario](docs/manual-usuario.md) |
| Quien la administra | [Manual de administración](docs/manual-administracion.md) |
| Quien la instala y mantiene | [Manual de despliegue](docs/manual-despliegue.md) y [referencia de configuración](docs/configuracion.md) |
| Quien la integra con otros sistemas | [Guía de la API](docs/api.md) |
| Quien resuelve problemas | [Errores conocidos](docs/errores-conocidos.md) y [diagnóstico](docs/manual-despliegue.md#diagnóstico) |
| Quien la desarrolla | [Cómo contribuir](CONTRIBUTING.md) y [el resto de la documentación](docs/README.md) |

## Desarrollo

```
backend/    API FastAPI, workers y planificador (Python, uv)
frontend/   Interfaz web (React, TypeScript, Mantine)
e2e/        Pruebas de uso (Playwright)
deploy/     Dockerfiles, nginx y pruebas del despliegue
docs/       Documentación
tools/      Utilidades del repositorio
```

```bash
make install     # dependencias
make check       # lint, formato, tipos y enlaces de la documentación
make test        # todas las pruebas (con Docker o Podman)
make up          # stack completo → http://localhost:8080
```

Flujo de trabajo, pruebas y convenciones: [CONTRIBUTING.md](CONTRIBUTING.md).
