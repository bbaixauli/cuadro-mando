import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Dataset } from '../../api/datasets'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const base = {
  description: null,
  query_id: null,
  table_id: null,
  current_snapshot: null,
  data_at: '2026-12-01T10:00:00Z',
  definition: null,
  permissions: ['view', 'edit', 'download'],
  llm_allowed: false,
} satisfies Partial<Dataset>

const ventas: Dataset = {
  ...base,
  id: 1,
  kind: 'query',
  name: 'Ventas',
  query_id: 10,
  columns: [
    { name: 'id', type: 'integer' },
    { name: 'provincia', type: 'string' },
  ],
}
const provincias: Dataset = {
  ...base,
  id: 2,
  kind: 'table',
  name: 'Provincias',
  table_id: 4,
  columns: [
    { name: 'nombre', type: 'string' },
    { name: 'comunidad', type: 'string' },
  ],
}
const combinado: Dataset = {
  ...base,
  id: 7,
  kind: 'combined',
  name: 'Ventas por comunidad',
  description: 'Cruce',
  columns: [
    { name: 'id', type: 'integer' },
    { name: 'comunidad', type: 'string' },
  ],
  definition: {
    sources: [
      { alias: 'ventas', dataset_id: 1 },
      {
        alias: 'provincias',
        dataset_id: 2,
        join: 'left',
        on: [{ source: 'ventas', column: 'provincia', other_column: 'nombre' }],
      },
    ],
    columns: [
      { source: 'ventas', column: 'id', name: 'id' },
      { source: 'provincias', column: 'comunidad', name: 'comunidad' },
    ],
  },
}

const resultado = {
  columns: combinado.columns,
  rows: [
    [1, 'Comunitat Valenciana'],
    [2, null],
  ],
  total: 2,
  limit: 100,
  offset: 0,
  snapshot_id: null,
  snapshot_finished_at: '2026-12-01T10:00:00Z',
}

async function choose(label: string, option: string) {
  await userEvent.click(screen.getByRole('combobox', { name: label }))
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

describe('datasets combinados', () => {
  it('lista solo los combinados, con los datos que cruzan', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/datasets': () => jsonResponse([ventas, provincias, combinado]),
    })
    renderApp({ path: '/combinados' })
    const fila = (await screen.findByRole('link', { name: 'Ventas por comunidad' })).closest('tr')!
    expect(within(fila).getByText('Ventas · Provincias')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Ventas' })).not.toBeInTheDocument()
    // Sin queries.create no se crean.
    expect(screen.queryByRole('link', { name: 'Nuevo dataset combinado' })).not.toBeInTheDocument()
  })

  it('define un cruce, lo previsualiza y lo crea', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/datasets': () => jsonResponse([ventas, provincias]),
      'POST /api/v1/datasets/preview': () => jsonResponse(resultado),
      'POST /api/v1/datasets': async (r) =>
        jsonResponse({ ...combinado, ...((await r.json()) as object) }, 201),
      'GET /api/v1/datasets/7': () => jsonResponse(combinado),
      'POST /api/v1/datasets/7/query': () => jsonResponse(resultado),
    })
    const { router } = renderApp({ path: '/combinados/nuevo' })

    await userEvent.type(await screen.findByRole('textbox', { name: 'Nombre' }), 'Comunidades')
    await choose('Datos del componente 1', 'Ventas')
    await choose('Datos del componente 2', 'Provincias')
    expect(screen.getByText('Al menos una condición para unir «provincias».')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Añadir condición' }))
    await choose('Columna anterior de la condición 1 del componente 2', 'provincia')
    await choose('Columna de la condición 1 del componente 2', 'nombre')
    await userEvent.click(screen.getByRole('radio', { name: 'Solo las que coinciden' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'Incluir provincias.nombre' }))
    await userEvent.clear(
      screen.getByRole('textbox', { name: 'Nombre de ventas.id en el resultado' }),
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Nombre de ventas.id en el resultado' }),
      'venta',
    )

    await userEvent.click(screen.getByRole('button', { name: 'Vista previa' }))
    const vista = await screen.findByRole('table', { name: 'Vista previa' })
    expect(within(vista).getByText('Comunitat Valenciana')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Crear' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/combinados/7'))
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/api/v1/datasets'))!
    expect(await post.json()).toEqual({
      name: 'Comunidades',
      description: null,
      definition: {
        sources: [
          { alias: 'ventas', dataset_id: 1 },
          {
            alias: 'provincias',
            dataset_id: 2,
            join: 'inner',
            on: [{ source: 'ventas', column: 'provincia', other_column: 'nombre' }],
          },
        ],
        columns: [
          { source: 'ventas', column: 'id', name: 'venta' },
          { source: 'ventas', column: 'provincia', name: 'provincia' },
          { source: 'provincias', column: 'comunidad', name: 'comunidad' },
        ],
      },
    })
  })

  it('abre los datos de uno guardado y su definición', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/datasets': () => jsonResponse([ventas, provincias, combinado]),
      'GET /api/v1/datasets/7': () => jsonResponse({ ...combinado, permissions: ['view'] }),
      'POST /api/v1/datasets/7/query': () => jsonResponse(resultado),
    })
    renderApp({ path: '/combinados/7' })
    const datos = await screen.findByRole('table', { name: 'Datos' })
    expect(within(datos).getByText('Comunitat Valenciana')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Compartir' })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: 'Definición' }))
    expect(screen.getByRole('textbox', { name: 'Alias del componente 2' })).toHaveValue(
      'provincias',
    )
    expect(screen.getByRole('checkbox', { name: 'Incluir provincias.nombre' })).not.toBeChecked()
    expect(screen.queryByRole('button', { name: 'Guardar' })).not.toBeInTheDocument()
  })
})
