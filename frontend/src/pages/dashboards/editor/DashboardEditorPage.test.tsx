import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { DashboardDetail } from '../../../api/dashboards'
import type { Dataset } from '../../../api/datasets'
import { jsonResponse, mockFetch, renderApp, sessionHandlers } from '../../../test/render'

vi.mock('../../../charts/EChart', () => ({
  EChart: ({ label }: { label: string }) => <figure aria-label={label} />,
}))

const cuadro: DashboardDetail = {
  id: 5,
  name: 'Comercial',
  description: null,
  owner: { id: 1, username: 'ana', display_name: 'Ana' },
  updated_at: '2026-12-01T10:00:00Z',
  published_at: null,
  unpublished_changes: true,
  permissions: ['view', 'edit'],
  system: false,
  draft: true,
  revision: 4,
  spec: { version: 1, row_height: 60, components: [], filters: [] },
}

const ventas: Dataset = {
  id: 7,
  kind: 'table',
  name: 'Ventas',
  query_id: null,
  table_id: 3,
  current_snapshot: null,
  permissions: ['view'],
  policy: null,
  columns: [
    { name: 'provincia', type: 'string', label: 'Provincia' },
    { name: 'importe', type: 'number', label: 'Importe' },
  ],
} as unknown as Dataset

const datos = {
  columns: [
    { name: 'provincia', type: 'string', label: 'Provincia' },
    { name: 'm0', type: 'number', label: 'Importe' },
  ],
  rows: [['Valencia', 150]],
  limit: 1000,
  snapshot_finished_at: null,
}

function handlers(extra: Record<string, (r: Request) => Response | Promise<Response>> = {}) {
  return {
    ...sessionHandlers(),
    'GET /api/v1/dashboards/5': () => jsonResponse(cuadro),
    'GET /api/v1/datasets': () => jsonResponse([ventas]),
    'POST /api/v1/dashboards/preview': () => jsonResponse(datos),
    ...extra,
  }
}

async function anadirBarras() {
  await userEvent.click(await screen.findByRole('button', { name: 'Añadir' }))
  await userEvent.click(await screen.findByRole('menuitem', { name: 'Barras' }))
  const panel = await screen.findByRole('complementary', { name: 'Configuración de bar-1' })
  await userEvent.click(within(panel).getByRole('combobox', { name: 'Dataset' }))
  await userEvent.click(await screen.findByRole('option', { name: 'Ventas' }))
  return panel
}

describe('editor de cuadros de mando', () => {
  it('añade y configura un componente con vista previa, deshace y guarda', async () => {
    const requests = mockFetch(
      handlers({
        'PUT /api/v1/dashboards/5': async (r) =>
          jsonResponse({ ...cuadro, ...((await r.json()) as object), revision: 5 }),
      }),
    )
    renderApp({ path: '/cuadros/5/editar' })
    const panel = await anadirBarras()
    // Sin dimensión el componente está incompleto y no se puede guardar.
    expect(within(panel).getByText('Faltan dimensiones para este tipo.')).toBeInTheDocument()

    await userEvent.click(within(panel).getByRole('combobox', { name: 'Dimensiones' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Provincia (provincia)' }))
    await userEvent.click(within(panel).getByRole('combobox', { name: 'Cálculo de la medida 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Suma' }))
    await userEvent.click(within(panel).getByRole('combobox', { name: 'Columna de la medida 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Importe (importe)' }))
    await userEvent.click(within(panel).getByRole('combobox', { name: 'Formato de la medida 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Euros' }))
    await userEvent.type(within(panel).getByRole('textbox', { name: 'Título' }), 'Ventas')

    // Vista previa en vivo con el componente sin guardar.
    const tarjeta = await screen.findByRole('region', { name: 'Ventas' })
    expect(
      await within(tarjeta).findByRole('figure', { name: 'Gráfico: Ventas' }),
    ).toBeInTheDocument()
    const previa = requests.filter((r) => r.url.endsWith('/dashboards/preview')).at(-1)!
    expect(await previa.json()).toMatchObject({
      component: {
        type: 'bar',
        data: {
          dataset_id: 7,
          dimensions: ['provincia'],
          measures: [{ func: 'sum', column: 'importe', format: 'currency:EUR' }],
        },
      },
    })

    // Escribir el título es un solo paso: deshacer lo quita entero, rehacer lo devuelve.
    await userEvent.click(screen.getByRole('button', { name: 'Deshacer (Ctrl+Z)' }))
    expect(within(panel).getByRole('textbox', { name: 'Título' })).toHaveValue('')
    await userEvent.click(screen.getByRole('button', { name: 'Rehacer (Ctrl+Mayús+Z)' }))
    expect(within(panel).getByRole('textbox', { name: 'Título' })).toHaveValue('Ventas')

    expect(screen.getByText('Cambios sin guardar')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Cambios guardados')).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    const cuerpo = (await put.json()) as { revision: number; spec: DashboardDetail['spec'] }
    expect(cuerpo.revision).toBe(4)
    expect(cuerpo.spec.components).toHaveLength(1)
    expect(cuerpo.spec.components[0]).toMatchObject({
      id: 'bar-1',
      title: 'Ventas',
      position: { x: 0, y: 0, w: 6, h: 6 },
    })
    expect(screen.queryByText('Cambios sin guardar')).not.toBeInTheDocument()
    // Guardar no reinicia el editor: sigue la selección y se puede deshacer.
    expect(screen.getByRole('complementary')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Deshacer (Ctrl+Z)' })).toBeEnabled()
  })

  it('avisa del conflicto si otra persona ha guardado y permite sobrescribir', async () => {
    let intentos = 0
    const requests = mockFetch(
      handlers({
        'PUT /api/v1/dashboards/5': async (r) => {
          intentos++
          const body = (await r.json()) as { revision: number }
          if (body.revision !== 9) {
            return jsonResponse(
              {
                error: {
                  code: 'revision_conflict',
                  message: 'Otra persona ha guardado',
                  detail: { revision: 9 },
                },
              },
              409,
            )
          }
          return jsonResponse({ ...cuadro, revision: 10 })
        },
      }),
    )
    renderApp({ path: '/cuadros/5/editar' })
    await userEvent.click(await screen.findByRole('button', { name: 'Añadir' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Texto' }))
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    const dialogo = await screen.findByRole('dialog', { name: 'Otra persona ha guardado cambios' })
    await userEvent.click(
      within(dialogo).getByRole('button', { name: 'Sobrescribir con mis cambios' }),
    )
    expect(await screen.findByText('Cambios guardados')).toBeInTheDocument()
    expect(intentos).toBe(3) // guardar, sobrescribir (409) y reintento con la revisión 9
    const ultimo = requests.filter((r) => r.method === 'PUT').at(-1)!
    expect(((await ultimo.json()) as { revision: number }).revision).toBe(9)
  })

  it('quita componentes y no deja guardar los incompletos', async () => {
    mockFetch(handlers())
    renderApp({ path: '/cuadros/5/editar' })
    await anadirBarras()
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(
      await screen.findByText(
        'Hay componentes o filtros sin terminar de configurar (marcados en amarillo).',
      ),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Quitar bar-1' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(screen.getByText(/Añade componentes con el botón «Añadir»/)).toBeInTheDocument(),
    )
  })

  it('configura un filtro de valores enlazado y con valor inicial', async () => {
    const barras = {
      id: 'bar-1',
      type: 'bar',
      title: 'Por provincia',
      position: { x: 0, y: 0, w: 6, h: 6 },
      data: {
        dataset_id: 7,
        dimensions: ['provincia'],
        measures: [{ func: 'count' }],
        columns: [],
        filters: [],
        sort: [],
        limit: 1000,
      },
      options: {},
    }
    const requests = mockFetch(
      handlers({
        'GET /api/v1/dashboards/5': () =>
          jsonResponse({ ...cuadro, spec: { ...cuadro.spec, components: [barras] } }),
        'POST /api/v1/dashboards/filter-values': () =>
          jsonResponse({
            options: [{ value: 'Alicante' }, { value: 'Valencia' }],
            value_type: 'string',
            truncated: false,
          }),
        'PUT /api/v1/dashboards/5': async (r) =>
          jsonResponse({ ...cuadro, ...((await r.json()) as object), revision: 5 }),
      }),
    )
    renderApp({ path: '/cuadros/5/editar' })
    await userEvent.click(await screen.findByRole('button', { name: 'Filtros' }))
    const cajon = await screen.findByRole('dialog', { name: 'Filtros globales' })
    await userEvent.click(within(cajon).getByRole('button', { name: 'Añadir filtro' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Lista de valores' }))
    const filtro = within(cajon).getByRole('group', { name: 'Lista de valores' })
    expect(within(filtro).getByText('Elige de dónde salen los valores del filtro.')).toBeVisible()

    // Sin origen no se puede guardar.
    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText(/filtros sin terminar/)).toBeInTheDocument()

    const abierto = await screen.findByRole('dialog', { name: 'Filtros globales' })
    const tarjeta = within(abierto).getByRole('group', { name: 'Lista de valores' })
    await userEvent.clear(within(tarjeta).getByRole('textbox', { name: 'Nombre' }))
    await userEvent.type(within(tarjeta).getByRole('textbox', { name: 'Nombre' }), 'Provincia')
    await userEvent.click(within(tarjeta).getByRole('combobox', { name: 'Dataset' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Ventas' }))
    await userEvent.click(within(tarjeta).getByRole('combobox', { name: 'Columna' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Provincia (provincia)' }))
    // Se enlaza solo con la columna del mismo nombre.
    expect(within(tarjeta).getByRole('combobox', { name: 'Por provincia' })).toHaveValue(
      'Provincia (provincia)',
    )
    await userEvent.click(within(tarjeta).getByRole('combobox', { name: 'Provincia (inicial)' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Valencia' }))

    // La vista previa ya usa el filtro con su valor inicial.
    await waitFor(async () => {
      const previa = requests.filter((r) => r.url.endsWith('/dashboards/preview')).at(-1)!
      expect(await previa.clone().json()).toMatchObject({ values: { 'filtro-1': ['Valencia'] } })
    })

    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Cambios guardados')).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    const cuerpo = (await put.json()) as { spec: DashboardDetail['spec'] }
    expect(cuerpo.spec.filters).toEqual([
      {
        id: 'filtro-1',
        label: 'Provincia',
        type: 'values',
        targets: [{ component_id: 'bar-1', column: 'provincia' }],
        source: { dataset_id: 7, column: 'provincia' },
        default: ['Valencia'],
      },
    ])
  })

  it('sin permiso de edición lleva a la vista', async () => {
    mockFetch({
      ...handlers(),
      'GET /api/v1/dashboards/5': () =>
        jsonResponse({ ...cuadro, permissions: ['view'], draft: false }),
    })
    const { router } = renderApp({ path: '/cuadros/5/editar' })
    await waitFor(() => expect(router.state.location.pathname).toBe('/cuadros/5'))
  })
})
