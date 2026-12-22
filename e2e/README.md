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
