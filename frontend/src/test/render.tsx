import { QueryClient } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import { vi } from 'vitest'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'
import { Providers } from '../app/Providers'
import { createQueryClient } from '../app/queryClient'
import type { Permission, User } from '../api/auth'
import { routes as appRoutes } from '../app/routes'

/** Renderiza la aplicación (o unas rutas concretas) en memoria con todos los proveedores. */
export function renderApp({
  path = '/',
  routes = appRoutes,
  queryClient = createQueryClient(),
}: { path?: string; routes?: RouteObject[]; queryClient?: QueryClient } = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const result = render(
    <Providers queryClient={queryClient} env="test">
      <RouterProvider router={router} />
    </Providers>,
  )
  return { ...result, router, queryClient }
}

/** Renderiza un componente suelto con los proveedores (tema, traducciones, consultas). */
export function renderWithProviders(ui: ReactElement, queryClient = createQueryClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <Providers queryClient={queryClient} env="test">
      {children}
    </Providers>
  )
  return render(ui, { wrapper })
}

/** Respuesta JSON para simular `fetch`. */
export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

type Handler = (request: Request) => Response | Promise<Response>

/**
 * Sustituye `fetch` por una función que responde según la ruta. Las claves pueden ser `'/ruta'`
 * (cualquier método) o `'POST /ruta'`. Devuelve la lista de peticiones recibidas.
 */
export function mockFetch(handlers: Record<string, Handler>) {
  const requests: Request[] = []
  const fn = async (input: RequestInfo | URL, init?: RequestInit) => {
    const request =
      input instanceof Request
        ? input
        : new Request(new URL(String(input), 'http://localhost'), init)
    requests.push(request.clone()) // copia: el manejador puede leer el cuerpo
    const { pathname } = new URL(request.url)
    const handler = handlers[`${request.method} ${pathname}`] ?? handlers[pathname]
    if (!handler) return jsonResponse({ error: { code: 'not_found', message: 'No existe' } }, 404)
    return handler(request)
  }
  vi.stubGlobal('fetch', fn)
  return requests
}

export function makeUser(overrides: Partial<User> = {}): User {
  return {
    id: 1,
    username: 'ana',
    display_name: 'Ana García',
    email: 'ana@example.org',
    auth_source: 'local',
    is_active: true,
    is_superuser: false,
    must_change_password: false,
    locked: false,
    last_login_at: null,
    created_at: '2026-01-01T00:00:00Z',
    roles: [],
    ...overrides,
  }
}

export const ALL_PERMISSIONS: Permission[] = [
  'users.manage',
  'roles.manage',
  'connections.manage',
  'queries.create',
  'dashboards.create',
  'tables.manage',
  'audit.view',
  'appearance.manage',
  'settings.manage',
  'deliveries.manage',
  'system.status',
]

/**
 * Manejadores comunes: sesión iniciada con `user` y endpoints de la página de inicio. Los
 * superusuarios tienen todos los permisos; el resto, los indicados.
 */
export function sessionHandlers(
  user: User | null = makeUser(),
  permissions: Permission[] = [],
): Record<string, Handler> {
  const effective = user?.is_superuser ? ALL_PERMISSIONS : permissions
  return {
    'GET /api/v1/auth/me': () =>
      user
        ? jsonResponse({ user, csrf_token: 'csrf-123', permissions: effective })
        : jsonResponse({ error: { code: 'not_authenticated', message: 'Inicia sesión' } }, 401),
    '/api/v1/info': () =>
      jsonResponse({ name: 'cuadro-mando', version: '1.2.3', environment: 'test' }),
    'GET /api/v1/favorites': () => jsonResponse([]),
    'GET /api/v1/me/home': () =>
      jsonResponse({
        welcome: null,
        featured: [],
        favorites: [],
        recent: [],
        suggested: [],
        scheduled: null,
        status: null,
      }),
    '/health/ready': () =>
      jsonResponse({
        status: 'ok',
        checks: {
          database: { status: 'ok', duration_ms: 1 },
          redis: { status: 'ok', duration_ms: 1 },
        },
      }),
  }
}
