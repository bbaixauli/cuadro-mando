import { QueryClient } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { vi } from 'vitest'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { Providers } from '../app/Providers'
import { createQueryClient } from '../app/queryClient'
import { routes as appRoutes } from '../app/routes'

/** Renderiza la aplicación (o unas rutas concretas) en memoria con todos los proveedores. */
export function renderApp({
  path = '/',
  routes = appRoutes,
  queryClient = createQueryClient(),
}: { path?: string; routes?: RouteObject[]; queryClient?: QueryClient } = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const result = render(
    <Providers queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return { ...result, router, queryClient }
}

/** Respuesta JSON para simular `fetch`. */
export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

/** Sustituye `fetch` por una función que responde según la ruta pedida. */
export function mockFetch(handlers: Record<string, () => Response | Promise<Response>>) {
  const fn = async (input: RequestInfo | URL) => {
    const url = new URL(input instanceof Request ? input.url : String(input), 'http://localhost')
    const handler = handlers[url.pathname]
    if (!handler) return jsonResponse({ error: { code: 'not_found', message: 'No existe' } }, 404)
    return handler()
  }
  vi.stubGlobal('fetch', fn)
  return fn
}
