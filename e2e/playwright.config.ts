import { defineConfig, devices } from '@playwright/test'

/**
 * Pruebas de uso (E2E).
 *
 * - Con `E2E_BASE_URL` definida se prueba contra un entorno ya levantado (p. ej. `docker compose`).
 * - Sin ella, Playwright construye y sirve el frontend con `vite preview`.
 */
const externalBaseUrl = process.env.E2E_BASE_URL
const isCI = !!process.env.CI

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 2 : 0,
  workers: isCI ? 2 : undefined,
  reporter: isCI
    ? [['github'], ['html', { open: 'never' }]]
    : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: externalBaseUrl ?? 'http://localhost:4173',
    locale: 'es-ES',
    timezoneId: 'Europe/Madrid',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: externalBaseUrl
    ? undefined
    : {
        command: 'npm run build && npm run preview -- --port 4173 --strictPort',
        cwd: '../frontend',
        url: 'http://localhost:4173',
        reuseExistingServer: !isCI,
        timeout: 120_000,
      },
})
