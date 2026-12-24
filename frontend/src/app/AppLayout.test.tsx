import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../test/render'

describe('AppLayout', () => {
  it('muestra la cabecera, el menú y el usuario', async () => {
    mockFetch(sessionHandlers())
    renderApp()

    // El único <h1> es el de la página, que también da nombre a la pestaña.
    expect(await screen.findByRole('heading', { level: 1, name: 'Inicio' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    await waitFor(() => expect(document.title).toBe('Inicio – Cuadro de mando'))
    expect(screen.getByRole('link', { name: 'Saltar al contenido principal' })).toHaveAttribute(
      'href',
      '#contenido',
    )
    expect(screen.getByRole('main')).toHaveAttribute('id', 'contenido')
    expect(await screen.findByRole('contentinfo')).toHaveTextContent(
      'Cuadro de mando · versión 1.2.3',
    )
    const menu = screen.getByRole('navigation', { name: 'Menú principal' })
    expect(menu).toHaveTextContent('Inicio')
    expect(menu).not.toHaveTextContent('Usuarios')
    expect(screen.getByRole('link', { name: 'Inicio' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: /^Menú de usuario/ })).toHaveTextContent('Ana García')
  })

  it('muestra la administración de usuarios a quien tiene el permiso', async () => {
    mockFetch(sessionHandlers(makeUser(), ['users.manage']))
    renderApp()

    expect(await screen.findByRole('link', { name: 'Usuarios' })).toHaveAttribute(
      'href',
      '/admin/usuarios',
    )
    expect(screen.queryByRole('link', { name: 'Roles' })).not.toBeInTheDocument()
  })

  it('el superusuario ve toda la administración', async () => {
    mockFetch(sessionHandlers(makeUser({ is_superuser: true })))
    renderApp()

    expect(await screen.findByRole('link', { name: 'Roles' })).toHaveAttribute(
      'href',
      '/admin/roles',
    )
    expect(screen.getByRole('link', { name: 'Usuarios' })).toBeInTheDocument()
  })

  it('sin el permiso, la ruta de administración lleva al inicio', async () => {
    mockFetch(sessionHandlers(makeUser(), ['users.manage']))
    const { router } = renderApp({ path: '/admin/roles' })

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })

  it('muestra la página 404 en rutas desconocidas', async () => {
    mockFetch(sessionHandlers())
    renderApp({ path: '/no/existe' })

    expect(await screen.findByRole('heading', { name: 'Página no encontrada' })).toBeInTheDocument()
  })
})

describe('HomePage', () => {
  it('muestra la versión y el estado del sistema', async () => {
    mockFetch(sessionHandlers())
    renderApp()

    expect(await screen.findByTestId('app-version')).toHaveTextContent(
      'Versión 1.2.3 · entorno test',
    )
    expect(await screen.findAllByText('Disponible')).toHaveLength(2)
  })

  it('marca como no disponible una dependencia caída', async () => {
    mockFetch({
      ...sessionHandlers(),
      '/health/ready': () =>
        jsonResponse(
          {
            status: 'error',
            checks: {
              database: { status: 'ok', duration_ms: 1 },
              redis: { status: 'error', duration_ms: 1, error: 'ConnectionError' },
            },
          },
          503,
        ),
    })
    renderApp()

    expect(await screen.findByText('No disponible')).toBeInTheDocument()
    expect(screen.getByText('Disponible')).toBeInTheDocument()
  })

  it('notifica los errores de la API con la referencia de la petición', async () => {
    mockFetch({
      ...sessionHandlers(),
      '/api/v1/info': () =>
        jsonResponse(
          { error: { code: 'internal_error', message: 'Error interno', request_id: 'abc123' } },
          500,
        ),
    })
    renderApp()

    expect(
      await screen.findByText('Error interno (Referencia: abc123)', {}, { timeout: 5000 }),
    ).toBeInTheDocument()
  })
})
