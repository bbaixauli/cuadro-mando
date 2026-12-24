import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Home } from '../api/home'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../test/render'

const vacio: Home = {
  welcome: null,
  featured: [],
  favorites: [],
  recent: [],
  suggested: [],
  scheduled: null,
  status: null,
}

function abrir(home: Partial<Home>, permissions: Parameters<typeof sessionHandlers>[1] = []) {
  mockFetch({
    ...sessionHandlers(makeUser(), permissions),
    'GET /api/v1/me/home': () => jsonResponse({ ...vacio, ...home }),
  })
  renderApp()
}

describe('página de inicio', () => {
  it('usuario nuevo: saludo, aviso de favoritos y cuadros para empezar', async () => {
    abrir({
      suggested: [{ object_type: 'dashboard', object_id: 4, name: 'Comercial', description: null }],
    })
    expect(await screen.findByText('Hola, Ana García.')).toBeInTheDocument()
    expect(await screen.findByText(/Aún no tienes favoritos/)).toBeInTheDocument()
    const empezar = screen.getByRole('region', { name: 'Para empezar' })
    expect(within(empezar).getByRole('link', { name: 'Comercial' })).toHaveAttribute(
      'href',
      '/cuadros/4',
    )
    expect(screen.queryByRole('region', { name: 'Sistema' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Consultas planificadas' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Nueva consulta' })).not.toBeInTheDocument()
  })

  it('favoritos, usados recientemente y planificadas', async () => {
    abrir(
      {
        favorites: [
          {
            object_type: 'table',
            object_id: 3,
            name: 'Calles',
            description: 'Callejero',
            created_at: '2026-12-20T10:00:00Z',
          },
        ],
        recent: [
          {
            object_type: 'query',
            object_id: 8,
            name: 'Recibos pendientes',
            description: null,
            used_at: '2026-12-24T09:12:00Z',
          },
        ],
        scheduled: {
          total: 12,
          failed_recently: 1,
          items: [
            {
              query_id: 8,
              name: 'Recibos pendientes',
              enabled: true,
              next_run_at: '2026-12-25T05:00:00Z',
              last_run: {
                status: 'failed',
                at: '2026-12-24T05:00:00Z',
                row_count: null,
                error: 'Tabla inexistente',
              },
              deliveries: null,
            },
            {
              query_id: 9,
              name: 'Padrón semanal',
              enabled: false,
              next_run_at: null,
              last_run: {
                status: 'success',
                at: '2026-12-21T06:00:00Z',
                row_count: 1234,
                error: null,
              },
              deliveries: { success: 2, failed: 0, pending: 0, skipped: 0 },
            },
          ],
        },
      },
      ['queries.create', 'dashboards.create'],
    )
    const favoritos = await screen.findByRole('region', { name: 'Favoritos' })
    expect(within(favoritos).getByRole('link', { name: 'Calles' })).toHaveAttribute(
      'href',
      '/tablas/3',
    )
    expect(
      within(favoritos).getByRole('button', { name: 'Quitar de favoritos: Calles' }),
    ).toBeInTheDocument()
    const recientes = screen.getByRole('table', { name: /Lo último que has abierto/ })
    expect(within(recientes).getByRole('link', { name: 'Recibos pendientes' })).toHaveAttribute(
      'href',
      '/consultas/8',
    )

    const planificadas = screen.getByRole('region', { name: 'Consultas planificadas' })
    expect(within(planificadas).getByText('1 con errores en 7 días')).toBeInTheDocument()
    expect(within(planificadas).getByText(/Se muestran 2 de 12/)).toBeInTheDocument()
    expect(within(planificadas).getByText('Tabla inexistente')).toBeInTheDocument()
    expect(within(planificadas).getByText('1234 filas')).toBeInTheDocument()
    expect(within(planificadas).getByText('2 entregados')).toBeInTheDocument()
    expect(within(planificadas).getByText('En pausa')).toBeInTheDocument()
    expect(within(planificadas).getByRole('link', { name: 'Recibos pendientes' })).toHaveAttribute(
      'href',
      '/consultas/8?pestana=planificacion',
    )

    expect(screen.getByRole('link', { name: 'Nueva consulta' })).toHaveAttribute(
      'href',
      '/consultas/nueva',
    )
    expect(screen.getByRole('link', { name: 'Nuevo cuadro de mando' })).toHaveAttribute(
      'href',
      '/cuadros?nuevo',
    )
  })

  it('estado compacto con «system.status»; el enlace, solo con «Gestionar conexiones»', async () => {
    const status: Home['status'] = [
      { key: 'database', status: 'ok' },
      { key: 'redis', status: 'ok' },
      { key: 'workers', status: 'ok', detail: '2' },
      { key: 'scheduler', status: 'error' },
    ]
    abrir({ status }, ['system.status'])
    const sistema = await screen.findByRole('region', { name: 'Sistema' })
    expect(within(sistema).getByText('2 activos')).toBeInTheDocument()
    expect(within(sistema).getByText('No disponible')).toBeInTheDocument()
    expect(within(sistema).getAllByText('Disponible')).toHaveLength(2)
    expect(
      within(sistema).queryByRole('link', { name: 'Ver el estado del sistema' }),
    ).not.toBeInTheDocument()
  })
})

describe('bienvenida y destacados', () => {
  it('muestra el texto por párrafos, sus enlaces y los destacados', async () => {
    abrir({
      welcome: {
        text: 'Bienvenidos al cuadro de mando.\nLos datos se actualizan cada noche.',
        links: [{ label: 'Soporte', url: 'https://intranet.example.org/soporte' }],
      },
      featured: [{ object_type: 'dashboard', object_id: 7, name: 'Dirección', description: null }],
    })
    const bienvenida = await screen.findByRole('region', { name: 'Bienvenida' })
    expect(within(bienvenida).getByText('Los datos se actualizan cada noche.')).toBeInTheDocument()
    expect(within(bienvenida).getByRole('link', { name: 'Soporte' })).toHaveAttribute(
      'target',
      '_blank',
    )
    const destacados = screen.getByRole('region', { name: 'Destacados' })
    expect(within(destacados).getByRole('link', { name: 'Dirección' })).toHaveAttribute(
      'href',
      '/cuadros/7',
    )
  })
})
