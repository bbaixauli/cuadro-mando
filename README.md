# cuadro-mando

Aplicación de cuadros de mando y explotación de información: conexión a BBDD Oracle, PostgreSQL y
MariaDB/MySQL, consultas SQL gobernadas por roles con ejecución planificada, cuadros de mando con filtros
globales, descargas CSV/Excel/JSON y API.

- Manual de despliegue (instalación, producción, copias, actualización): [docs/manual-despliegue.md](docs/manual-despliegue.md)
- Manual de administración (usuarios, permisos, conexiones, seguridad de datos): [docs/manual-administracion.md](docs/manual-administracion.md)
- Referencia de configuración (variables `CM_*`): [docs/configuracion.md](docs/configuracion.md)
- Errores conocidos y diagnóstico: [docs/errores-conocidos.md](docs/errores-conocidos.md)
- Análisis y arquitectura: [docs/analisis-arquitectura.md](docs/analisis-arquitectura.md)
- Plan de proyecto: [docs/plan.md](docs/plan.md)
- Cómo contribuir: [CONTRIBUTING.md](CONTRIBUTING.md)

## Estructura

```
backend/    API FastAPI, workers y scheduler (Python)
frontend/   Interfaz web (React + TypeScript)
e2e/        Pruebas de uso (Playwright)
deploy/     Docker y despliegue
docs/       Documentación
```

## Inicio rápido

```bash
make install
make check
make up          # stack completo en Docker → http://localhost:8080
```

Despliegue, proxy y CAs propias: [deploy/README.md](deploy/README.md).
