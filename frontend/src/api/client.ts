import createClient, { type Middleware } from 'openapi-fetch'
import { ApiError, isErrorEnvelope, NetworkError } from './errors'
import type { paths } from './schema'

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
api.use(errorMiddleware)

/** Devuelve `data` o lanza el error; para usar en `queryFn` de TanStack Query. */
export function unwrap<T>(result: { data?: T; error?: unknown }): T {
  if (result.error !== undefined) throw result.error
  return result.data as T
}
