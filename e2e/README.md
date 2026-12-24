# Pruebas E2E

Pruebas de uso con [Playwright](https://playwright.dev/).

```bash
npm ci
npx playwright install chromium   # en CI: npm run install-browsers (incluye dependencias del sistema)
npm test                          # construye y sirve el frontend automáticamente
npm run test:ui                   # modo interactivo
npm run report                    # abre el último informe HTML
```

Para probar contra un entorno ya levantado (por ejemplo, el stack de `docker compose`):

```bash
E2E_BASE_URL=http://localhost:8080 npm test
```

`tests/envios.spec.ts` comprueba los correos en [Mailpit](https://mailpit.axllent.org/), el
servidor de correo del stack de pruebas (`deploy/tests/compose.e2e.yaml`); su API se indica con
`E2E_MAILPIT_URL` (por defecto `http://localhost:18025`). El mismo test entrega en la carpeta de
red del servicio `samba` (recurso `envios`, usuario `envios`) y en el servidor SFTP del servicio
`sftp` (carpeta `subidas`, aceptando su huella desde el formulario), comprueba las rutas en el
historial y reenvía una entrega.

Convenciones:

- Un fichero `*.spec.ts` por flujo de usuario en `tests/`.
- Localizadores accesibles (`getByRole`, `getByLabel`) antes que selectores CSS.
- Navegador con `locale` `es-ES` y zona horaria `Europe/Madrid`.
- `tests/accesibilidad.spec.ts` pasa [axe-core](https://github.com/dequelabs/axe-core) con las reglas
  de WCAG 2.1 A y AA por las pantallas principales, en claro y en oscuro, y falla con cualquier
  incidencia grave o crítica. Una pantalla nueva se añade a su lista.

## Capturas de la documentación

`capturas/documentacion.spec.ts` genera las capturas de `docs/img` con datos de ejemplo. No forma
parte de `npm test`: el proyecto `capturas` solo se añade con `CAPTURAS=1`. Debe ejecutarse contra un
stack limpio, para que no salgan los datos de las demás pruebas:

```bash
make docs-capturas    # desde la raíz: levanta un stack limpio, genera las capturas y lo para
```
