import AxeBuilder from '@axe-core/playwright'
import {
  expect,
  request as playwrightRequest,
  type APIRequestContext,
  type Page,
} from '@playwright/test'

/** Sesión del administrador guardada por el proyecto `setup`. */
export const ADMIN_STATE = '.auth/admin.json'
export const ADMIN_USER = 'admin'
export const ADMIN_INITIAL_PASSWORD =
  process.env.E2E_ADMIN_INITIAL_PASSWORD ?? 'Cambiar-Esta-Clave-1'
export const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD ?? 'E2e-Clave-Segura-2026'
export const ANONYMOUS = { cookies: [], origins: [] }

/** Contexto de API autenticado como administrador, con la cabecera CSRF configurada. */
export async function adminApi(baseURL: string, storageState: string): Promise<APIRequestContext> {
  const ctx = await playwrightRequest.newContext({ baseURL, storageState })
  const me = await ctx.get('/api/v1/auth/me')
  const { csrf_token } = (await me.json()) as { csrf_token: string }
  await ctx.dispose()
  return playwrightRequest.newContext({
    baseURL,
    storageState,
    extraHTTPHeaders: { 'X-CSRF-Token': csrf_token },
  })
}

/** Nombre único para datos creados en una prueba. */
export function unique(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`
}

/** Conexión al PostgreSQL del propio stack (tablas de la aplicación); devuelve id y nombre. */
export async function createStackConnection(
  api: APIRequestContext,
): Promise<{ id: number; name: string }> {
  const server = await (
    await api.post('/api/v1/db-servers', {
      data: {
        name: unique('PG'),
        engine: 'postgresql',
        host: 'postgres',
        database: 'cuadro_mando',
      },
    })
  ).json()
  const credential = await (
    await api.post('/api/v1/db-credentials', {
      data: { name: unique('Cred'), username: 'cuadro_mando', password: 'cuadro_mando' },
    })
  ).json()
  const name = unique('Consultas')
  const created = await api.post('/api/v1/connections', {
    data: { name, server_id: server.id, credential_id: credential.id, default_schema: 'public' },
  })
  if (created.status() !== 201) throw new Error(await created.text())
  return { id: (await created.json()).id, name }
}

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']

/** axe-core con WCAG 2.1 A y AA: falla con incidencias graves o críticas. */
export async function expectAccessible(page: Page, screen: string) {
  // Tras pintar: animaciones de Mantine y cargas de datos.
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(300)
  const result = await new AxeBuilder({ page }).withTags(WCAG).analyze()
  const graves = result.violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .map((v) => ({
      regla: v.id,
      impacto: v.impact,
      descripcion: v.help,
      nodos: v.nodes.slice(0, 5).map((n) => `${n.html.slice(0, 160)} → ${n.failureSummary}`),
    }))
  expect(graves, `${screen}: ${JSON.stringify(graves, null, 2)}`).toEqual([])
}
