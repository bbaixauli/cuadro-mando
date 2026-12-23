import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { TableDetail } from '../../api/tables'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const tabla: TableDetail = {
  id: 3,
  name: 'Oficinas',
  description: 'Catálogo',
  owner: { id: 1, username: 'ana', display_name: 'Ana García' },
  row_count: 1,
  dataset_id: 30,
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'edit', 'execute', 'download'],
  columns: [
    { name: 'codigo', type: 'string', label: 'Código', required: true },
    { name: 'plazas', type: 'integer', label: null, required: false },
    { name: 'activa', type: 'boolean', label: null, required: false },
  ],
  key_columns: ['codigo'],
}

const filas = {
  items: [{ id: 1, values: { codigo: 'V1', plazas: 10, activa: true } }],
  total: 1,
  offset: 0,
  limit: 50,
}

describe('tablas internas', () => {
  it('lista las tablas y crea una nueva', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['tables.manage']),
      'GET /api/v1/tables': () => jsonResponse([tabla]),
      'POST /api/v1/tables': async (r) =>
        jsonResponse({ ...tabla, id: 9, ...((await r.json()) as object) }, 201),
      'GET /api/v1/tables/9': () => jsonResponse({ ...tabla, id: 9, name: 'Festivos' }),
      'GET /api/v1/tables/9/rows': () => jsonResponse({ ...filas, items: [], total: 0 }),
    })
    const { router } = renderApp({ path: '/tablas' })

    const fila = (await screen.findByRole('link', { name: 'Oficinas' })).closest('tr')!
    expect(within(fila).getByText('Ana García')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Nueva tabla' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Nombre' }), 'Festivos')
    await userEvent.clear(screen.getByRole('textbox', { name: 'Nombre de la columna 1' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Nombre de la columna 1' }), 'fecha')
    await userEvent.click(screen.getByRole('combobox', { name: 'Tipo de la columna 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Fecha' }))
    await userEvent.click(screen.getByRole('button', { name: 'Añadir columna' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Nombre de la columna 2' }), 'motivo')
    await userEvent.click(screen.getByRole('checkbox', { name: 'Columna 2 obligatoria' }))
    await userEvent.click(screen.getByRole('button', { name: 'Crear tabla' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/tablas/9'))
    const post = requests.find((r) => r.method === 'POST')!
    expect(await post.json()).toEqual({
      name: 'Festivos',
      description: null,
      columns: [
        { name: 'fecha', type: 'date', label: null, required: false },
        { name: 'motivo', type: 'string', label: null, required: true },
      ],
      key_columns: ['fecha'],
    })
  })

  it('sin permiso no puede crear tablas', async () => {
    mockFetch({ ...sessionHandlers(), 'GET /api/v1/tables': () => jsonResponse([]) })
    renderApp({ path: '/tablas' })
    expect(await screen.findByText('No hay tablas internas que puedas ver.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Nueva tabla' })).not.toBeInTheDocument()
  })

  it('edita y añade filas en la rejilla', async () => {
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tables/3': () => jsonResponse(tabla),
      'GET /api/v1/tables/3/rows': () => jsonResponse(filas),
      'PUT /api/v1/tables/3/rows/1': async (r) =>
        jsonResponse({ id: 1, ...((await r.json()) as object) }),
      'POST /api/v1/tables/3/rows': () =>
        jsonResponse(
          {
            error: {
              code: 'invalid_table_data',
              message: 'Ya existe una fila con esa clave',
            },
          },
          422,
        ),
    })
    renderApp({ path: '/tablas/3' })
    const rejilla = await screen.findByRole('table', { name: 'Filas de la tabla' })
    expect(await within(rejilla).findByText('V1')).toBeInTheDocument()
    expect(within(rejilla).getByText('✓')).toBeInTheDocument()

    await userEvent.click(within(rejilla).getByRole('button', { name: 'Editar la fila 1' }))
    const plazas = within(rejilla).getByRole('textbox', { name: 'plazas de la fila 1' })
    await userEvent.clear(plazas)
    await userEvent.type(plazas, '12')
    await userEvent.click(within(rejilla).getByRole('checkbox', { name: 'activa de la fila 1' }))
    await userEvent.click(within(rejilla).getByRole('button', { name: 'Guardar la fila' }))
    expect(await screen.findByText('Fila guardada')).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    expect(await put.json()).toEqual({ values: { codigo: 'V1', plazas: '12', activa: false } })

    await userEvent.click(screen.getByRole('button', { name: 'Añadir fila' }))
    await userEvent.type(
      within(rejilla).getByRole('textbox', { name: 'Código de la fila nueva' }),
      'V1{enter}',
    )
    expect(await screen.findByText('Ya existe una fila con esa clave')).toBeInTheDocument()
  })

  it('muestra los errores por línea de una importación', async () => {
    // Vitest no sabe leer un Blob de jsdom dentro de un Request: el cuerpo no importa aquí.
    const enviados: [string, unknown][] = []
    vi.stubGlobal(
      'FormData',
      class {
        append(name: string, value: unknown) {
          enviados.push([name, value])
        }
      },
    )
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tables/3': () => jsonResponse(tabla),
      'GET /api/v1/tables/3/rows': () => jsonResponse(filas),
      'POST /api/v1/tables/3/import': () =>
        jsonResponse(
          {
            error: {
              code: 'invalid_table_data',
              message: 'El fichero tiene errores: no se ha importado nada',
              detail: { errors: [{ row: 3, message: 'plazas: no es un número entero' }] },
            },
          },
          422,
        ),
    })
    renderApp({ path: '/tablas/3' })
    await userEvent.click(await screen.findByRole('button', { name: 'Importar' }))
    const dialogo = await screen.findByRole('dialog', { name: 'Importar filas' })
    const fichero = new File(['codigo,plazas\nV2,muchas\n'], 'datos.csv', { type: 'text/csv' })
    await userEvent.upload(dialogo.querySelector<HTMLInputElement>('input[type=file]')!, fichero)
    await userEvent.click(within(dialogo).getByText('Reemplazar todo'))
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Importar' }))

    const errores = await within(dialogo).findByRole('table', {
      name: 'Errores (línea del fichero y problema):',
    })
    expect(within(errores).getByText('plazas: no es un número entero')).toBeInTheDocument()
    expect(within(errores).getByText('3')).toBeInTheDocument()
    expect(enviados.map(([name]) => name)).toEqual(['file', 'mode'])
    expect(enviados[1]![1]).toBe('replace')
  })

  it('quien solo puede ver la tabla ve sus datos sin editar', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tables/3': () => jsonResponse({ ...tabla, permissions: ['view'] }),
      'POST /api/v1/datasets/30/query': () =>
        jsonResponse({
          columns: [{ name: 'codigo', type: 'string', label: 'Código' }],
          rows: [['V1']],
          total: 1,
          limit: 100,
          offset: 0,
          snapshot_id: 1,
          snapshot_finished_at: '2026-12-01T10:00:00Z',
        }),
    })
    renderApp({ path: '/tablas/3' })
    expect(await screen.findByRole('table', { name: 'Datos' })).toHaveTextContent('V1')
    expect(screen.queryByRole('tab', { name: 'Definición' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Añadir fila' })).not.toBeInTheDocument()
  })
})
