import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { jsonResponse, mockFetch, renderApp } from '../test/render'
import { SchemaExplorer } from './SchemaExplorer'

const tables = {
  schema_name: 'ventas',
  truncated: false,
  cached_at: '2026-12-01T10:00:00Z',
  tables: [
    {
      name: 'clientes',
      kind: 'table',
      comment: 'Maestro de clientes',
      columns: [
        { name: 'id', type: 'bigint', nullable: false },
        { name: 'provincia', type: 'text', nullable: true },
      ],
    },
    {
      name: 'resumen',
      kind: 'view',
      comment: null,
      columns: [{ name: 'total', type: 'numeric', nullable: true }],
    },
  ],
}

function explorerApi() {
  return {
    'GET /api/v1/connections/3/schemas': () =>
      jsonResponse({
        schemas: ['public', 'ventas'],
        default_schema: 'ventas',
        engine: 'postgresql',
        cached_at: '2026-12-01T10:00:00Z',
      }),
    'GET /api/v1/connections/3/schemas/ventas/tables': () => jsonResponse(tables),
    'GET /api/v1/connections/3/schemas/public/tables': () =>
      jsonResponse({ ...tables, schema_name: 'public', tables: [] }),
  }
}

function renderExplorer(onPick = vi.fn()) {
  renderApp({
    routes: [{ path: '/', element: <SchemaExplorer connectionId={3} onPick={onPick} /> }],
  })
  return onPick
}

describe('explorador de esquemas', () => {
  it('abre el esquema por defecto con sus tablas y vistas', async () => {
    mockFetch(explorerApi())
    renderExplorer()

    expect(await screen.findByText('clientes')).toBeInTheDocument()
    expect(screen.getByText('Maestro de clientes')).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Esquema' })).toHaveValue('ventas')
    expect(screen.getByText('vista')).toBeInTheDocument()
  })

  it('busca por nombre de columna y avisa al elegir una', async () => {
    mockFetch(explorerApi())
    const onPick = renderExplorer()

    await screen.findByText('clientes')
    await userEvent.type(screen.getByLabelText('Buscar tabla o columna'), 'provin')

    expect(screen.queryByText('resumen')).not.toBeInTheDocument()
    await userEvent.click(await screen.findByText('provincia'))
    expect(onPick).toHaveBeenCalledWith('provincia')
  })

  it('cambia de esquema', async () => {
    mockFetch(explorerApi())
    renderExplorer()

    await screen.findByText('clientes')
    await userEvent.click(screen.getByRole('combobox', { name: 'Esquema' }))
    await userEvent.click(await screen.findByRole('option', { name: 'public' }))

    expect(await screen.findByText('No hay tablas visibles en este esquema.')).toBeInTheDocument()
  })

  it('refresca sin caché', async () => {
    const requests = mockFetch(explorerApi())
    renderExplorer()

    await screen.findByText('clientes')
    await userEvent.click(screen.getByRole('button', { name: 'Volver a leer de la base de datos' }))

    await waitFor(() => {
      const refreshed = requests.filter(
        (r) => new URL(r.url).searchParams.get('refresh') === 'true',
      )
      expect(refreshed.map((r) => new URL(r.url).pathname)).toEqual([
        '/api/v1/connections/3/schemas',
        '/api/v1/connections/3/schemas/ventas/tables',
      ])
    })
  })

  it('muestra el error de la fuente', { timeout: 10_000 }, async () => {
    mockFetch({
      'GET /api/v1/connections/3/schemas': () =>
        jsonResponse(
          { error: { code: 'source_error', message: 'Error de la base de datos de origen: x' } },
          502,
        ),
    })
    renderExplorer()

    // Los 5xx se reintentan dos veces antes de mostrar el error.
    const alerta = await screen.findByRole('alert', {}, { timeout: 6000 })
    expect(within(alerta).getByText(/Error de la base de datos de origen/)).toBeInTheDocument()
  })
})
