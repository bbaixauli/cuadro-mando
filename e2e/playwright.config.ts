import { defineConfig, devices } from '@playwright/test'

/**
 * Pruebas de uso (E2E) contra el stack completo (backend + frontend).
 *
 * - `E2E_BASE_URL`: dirección del stack (por defecto http://localhost:8080, `make up`).
 * - `make test-compose` levanta un stack limpio, ejecuta las pruebas y lo para.
 * - El proyecto `setup` inicia sesión como administrador y guarda el estado en `.auth/admin.json`.
 * - Con `CAPTURAS=1` se añade el proyecto `capturas`, que genera las capturas de la documentación
 *   (`make docs-capturas`).
 */
import { ADMIN_STATE } from './tests/support'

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
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8080',
    locale: 'es-ES',
    timezoneId: 'Europe/Madrid',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    { name: 'setup', testMatch: /.*\.setup\.ts/ },
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], storageState: ADMIN_STATE },
      dependencies: ['setup'],
    },
    ...(process.env.CAPTURAS
      ? [
          {
            name: 'capturas',
            testDir: './capturas',
            use: { ...devices['Desktop Chrome'], storageState: ADMIN_STATE },
            dependencies: ['setup'],
          },
        ]
      : []),
  ],
})
