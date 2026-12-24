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
