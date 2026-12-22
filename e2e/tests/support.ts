import { request as playwrightRequest, type APIRequestContext } from '@playwright/test'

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
