# Documentación

| Para | Documento |
| --- | --- |
| Quien usa la aplicación | [Manual de usuario](manual-usuario.md) |
| Quien la administra | [Manual de administración](manual-administracion.md) |
| Quien la instala y mantiene | [Manual de despliegue](manual-despliegue.md) y [referencia de configuración](configuracion.md) |
| Quien la integra con otros sistemas | [Guía de la API](api.md) |
| Quien resuelve problemas | [Errores conocidos](errores-conocidos.md) y [diagnóstico](manual-despliegue.md#diagnóstico) |
| Quien la desarrolla | [Cómo contribuir](../CONTRIBUTING.md), [backend](../backend/README.md), [frontend](../frontend/README.md), [pruebas E2E](../e2e/README.md), [BBDD interna](bbdd-interna.md), [análisis y arquitectura](analisis-arquitectura.md), [plan](plan.md) [plan de apariencia configurable](plan-estilos.md) [plan de configuración desde la administración](plan-administracion.md), [plan de envíos](plan-envios.md) [plan de la página de inicio](plan-inicio.md) y [plan de inicio de sesión único (OIDC)](plan-sso.md) |

Generado desde el código (no se edita a mano): la parte de referencia de
[configuracion.md](configuracion.md) (`make docs-config`), [errores-conocidos.md](errores-conocidos.md)
(`make docs`) y las capturas de [img/](img/) (`make docs-capturas`, con Playwright contra un stack
limpio). `make docs-check` comprueba los enlaces.
