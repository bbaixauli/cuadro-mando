import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import {
  ALL_PERMISSIONS,
  jsonResponse,
  makeUser,
  mockFetch,
  renderApp,
  sessionHandlers,
} from '../test/render'

describe('autenticación', () => {
  it('sin sesión redirige al login recordando la página', async () => {
    mockFetch(sessionHandlers(null))
    const { router } = renderApp({ path: '/admin/usuarios' })

    expect(await screen.findByRole('heading', { name: 'Iniciar sesión' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
    expect(router.state.location.search).toBe('?next=%2Fadmin%2Fusuarios')
  })

  it('inicia sesión y vuelve a la página solicitada', async () => {
    const user = makeUser({ is_superuser: true })
    const requests = mockFetch({
      ...sessionHandlers(null),
      'POST /api/v1/auth/login': () =>
        jsonResponse({ user, csrf_token: 'c', permissions: ALL_PERMISSIONS }),
      'GET /api/v1/users': () => jsonResponse({ items: [user], total: 1, offset: 0, limit: 25 }),
    })
    const { router } = renderApp({ path: '/login?next=%2Fadmin%2Fusuarios' })

    await userEvent.type(await screen.findByLabelText('Usuario'), 'ana')
    await userEvent.type(screen.getByLabelText('Contraseña'), 'Secreta-123456')
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/usuarios'))
    const login = requests.find((r) => r.url.endsWith('/api/v1/auth/login'))
    expect(await login?.json()).toEqual({ username: 'ana', password: 'Secreta-123456' })
  })

  it('no redirige a sitios externos tras el login', async () => {
    mockFetch({
      ...sessionHandlers(null),
      'POST /api/v1/auth/login': () =>
        jsonResponse({ user: makeUser(), csrf_token: 'c', permissions: [] }),
    })
    const { router } = renderApp({ path: '/login?next=%2F%2Fmalicioso.example' })

    await userEvent.type(await screen.findByLabelText('Usuario'), 'ana')
    await userEvent.type(screen.getByLabelText('Contraseña'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })

  it('muestra el error de credenciales', async () => {
    mockFetch({
      ...sessionHandlers(null),
      'POST /api/v1/auth/login': () =>
        jsonResponse(
          { error: { code: 'invalid_credentials', message: 'Usuario o contraseña incorrectos' } },
          401,
        ),
    })
    renderApp({ path: '/login' })

    await userEvent.type(await screen.findByLabelText('Usuario'), 'ana')
    await userEvent.type(screen.getByLabelText('Contraseña'), 'mala')
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Usuario o contraseña incorrectos')
  })

  it('obliga a cambiar la contraseña y muestra los fallos de política', async () => {
    let user = makeUser({ must_change_password: true })
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/auth/me': () => jsonResponse({ user, csrf_token: 'csrf-123', permissions: [] }),
      'POST /api/v1/auth/password': async (req) => {
        const body = (await req.json()) as { new_password: string }
        if (body.new_password === 'corta') {
          return jsonResponse(
            {
              error: {
                code: 'password_policy',
                message: 'La contraseña no cumple la política',
                detail: ['Debe tener al menos 12 caracteres.'],
              },
            },
            422,
          )
        }
        user = makeUser()
        return new Response(null, { status: 204 })
      },
    })
    document.cookie = 'cm_csrf=csrf-cookie'
    const { router } = renderApp({ path: '/' })

    expect(
      await screen.findByText('Debes establecer una contraseña nueva antes de continuar.'),
    ).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/cambiar-password')

    await userEvent.type(screen.getByLabelText('Contraseña actual'), 'Inicial-123456')
    await userEvent.type(screen.getByLabelText('Contraseña nueva'), 'corta')
    await userEvent.type(screen.getByLabelText('Repite la contraseña nueva'), 'otra')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(screen.getByText('Las contraseñas no coinciden')).toBeInTheDocument()

    await userEvent.clear(screen.getByLabelText('Repite la contraseña nueva'))
    await userEvent.type(screen.getByLabelText('Repite la contraseña nueva'), 'corta')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Debe tener al menos 12 caracteres.')).toBeInTheDocument()

    for (const field of ['Contraseña nueva', 'Repite la contraseña nueva']) {
      await userEvent.clear(screen.getByLabelText(field))
      await userEvent.type(screen.getByLabelText(field), 'Nueva-Valida-2026')
    }
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
    const change = requests.filter((r) => r.url.endsWith('/api/v1/auth/password')).at(-1)
    expect(change?.headers.get('X-CSRF-Token')).toBe('csrf-cookie')
  })

  it('cierra la sesión desde el menú de usuario', async () => {
    let loggedIn = true
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/auth/me': () =>
        loggedIn
          ? jsonResponse({ user: makeUser(), csrf_token: 'c', permissions: [] })
          : jsonResponse({ error: { code: 'not_authenticated', message: 'x' } }, 401),
      'POST /api/v1/auth/logout': () => {
        loggedIn = false
        return new Response(null, { status: 204 })
      },
    })
    const { router } = renderApp()

    await userEvent.click(await screen.findByRole('button', { name: /^Menú de usuario/ }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Cerrar sesión' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
  })

  it('si la sesión caduca durante el uso vuelve al login', async () => {
    mockFetch({
      ...sessionHandlers(makeUser({ is_superuser: true })),
      'GET /api/v1/users': () =>
        jsonResponse({ error: { code: 'not_authenticated', message: 'Sesión caducada' } }, 401),
    })
    const { router } = renderApp({ path: '/admin/usuarios' })

    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
  })
})
