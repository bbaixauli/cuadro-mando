import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { jsonResponse, mockFetch, renderApp } from '../test/render'

const okHandlers = {
  '/api/v1/info': () =>
    jsonResponse({ name: 'cuadro-mando', version: '1.2.3', environment: 'test' }),
  '/health/ready': () =>
    jsonResponse({
      status: 'ok',
      checks: {
        database: { status: 'ok', duration_ms: 1 },
        redis: { status: 'ok', duration_ms: 1 },
      },
    }),
}

describe('AppLayout', () => {
  it('muestra la cabecera y el menú principal', async () => {
    mockFetch(okHandlers)
    renderApp()

    expect(screen.getByRole('heading', { level: 1, name: 'Cuadro de mando' })).toBeInTheDocument()
    const menu = screen.getByRole('navigation', { name: 'Menú principal' })
    expect(menu).toHaveTextContent('Inicio')
    expect(await screen.findByRole('link', { name: 'Inicio' })).toHaveAttribute(
      'aria-current',
      'page',
    )
  })

  it('muestra la página 404 en rutas desconocidas', () => {
    mockFetch(okHandlers)
    renderApp({ path: '/no/existe' })

    expect(screen.getByRole('heading', { name: 'Página no encontrada' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Volver al inicio' })).toHaveAttribute('href', '/')
  })
})

describe('HomePage', () => {
  it('muestra la versión y el estado del sistema', async () => {
    mockFetch(okHandlers)
    renderApp()

    expect(await screen.findByTestId('app-version')).toHaveTextContent(
      'Versión 1.2.3 · entorno test',
    )
    expect(await screen.findAllByText('Disponible')).toHaveLength(2)
  })

  it('marca como no disponible una dependencia caída', async () => {
    mockFetch({
      ...okHandlers,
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
      ...okHandlers,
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
