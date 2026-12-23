import createClient, { type Middleware } from 'openapi-fetch'
import { ApiError, isErrorEnvelope, NetworkError } from './errors'
import type { paths } from './schema'

const CSRF_COOKIE = 'cm_csrf'
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS'])

export function readCookie(name: string): string | undefined {
  const prefix = `${name}=`
  return document.cookie
    .split('; ')
    .find((c) => c.startsWith(prefix))
    ?.slice(prefix.length)
}

/** Añade la cabecera CSRF (doble envío) en los métodos que modifican datos. */
const csrfMiddleware: Middleware = {
  onRequest({ request }) {
    if (SAFE_METHODS.has(request.method)) return undefined
    const token = readCookie(CSRF_COOKIE)
    if (token) request.headers.set('X-CSRF-Token', decodeURIComponent(token))
    return request
  },
}

/**
 * «Ver como usuario»: añade la cabecera con el usuario que se está viendo (salvo en la propia
 * autenticación, que sigue siendo la del administrador).
 */
const viewAsMiddleware: Middleware = {
  onRequest({ request }) {
    if (new URL(request.url).pathname.startsWith('/api/v1/auth/')) return undefined
    const raw = sessionStorage.getItem('cm_view_as')
    if (!raw) return undefined
    try {
      const id = (JSON.parse(raw) as { user: { id: number } }).user.id
      request.headers.set('X-View-As', String(id))
    } catch {
      return undefined
    }
    return request
  },
}

/** Convierte cualquier respuesta no 2xx en `ApiError` y los fallos de red en `NetworkError`. */
const errorMiddleware: Middleware = {
  async onResponse({ response }) {
    if (response.ok) return undefined
    let body: unknown
    try {
      body = await response.clone().json()
    } catch {
      body = undefined
    }
    throw new ApiError(
      response.status,
      isErrorEnvelope(body) ? body.error : undefined,
      `Error ${response.status}`,
    )
  },
  onError({ error }) {
    if (error instanceof ApiError) return error
    return new NetworkError(error)
  },
}

/** Cliente tipado de la API (rutas relativas: en producción nginx hace de proxy; en desarrollo, Vite). */
export const api = createClient<paths>({
  // Origen de la página: equivale a rutas relativas y permite construir Request también en Node.
  baseUrl: globalThis.location.origin,
  credentials: 'same-origin',
  // Resuelve fetch en cada llamada (permite sustituirlo en pruebas).
  fetch: (request) => globalThis.fetch(request),
})
api.use(csrfMiddleware, viewAsMiddleware, errorMiddleware)

/** Devuelve `data` o lanza el error; para usar en `queryFn` de TanStack Query. */
export function unwrap<T>(result: { data?: T; error?: unknown }): T {
  if (result.error !== undefined) throw result.error
  return result.data as T
}
