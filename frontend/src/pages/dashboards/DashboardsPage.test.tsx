import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { DashboardDetail, DashboardSummary } from '../../api/dashboards'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import { llmData } from '../../test/llm'

// ECharts necesita medir el DOM: aquí basta con su nombre accesible.
vi.mock('../../charts/EChart', () => ({
  EChart: ({ label }: { label: string }) => <figure aria-label={label} />,
}))

const resumen: DashboardSummary = {
  id: 4,
  name: 'Comercial',
  description: 'Ventas por provincia',
  owner: { id: 1, username: 'ana', display_name: 'Ana García' },
  updated_at: '2026-12-01T10:00:00Z',
  published_at: '2026-12-01T10:00:00Z',
  unpublished_changes: true,
  permissions: ['view', 'edit'],
  system: false,
}

const detalle: DashboardDetail = {
  ...resumen,
  draft: false,
  revision: 3,
  spec: {
    version: 1,
    row_height: 60,
    filters: [],
    components: [
      {
        id: 'ventas',
        type: 'bar',
        title: 'Por provincia',
        position: { x: 0, y: 0, w: 6, h: 4 },
        data: {
          dataset_id: 7,
          dimensions: ['provincia'],
          measures: [{ func: 'sum', column: 'importe', label: null, format: null }],
          columns: [],
          filters: [],
          sort: [],
          limit: 1000,
        },
        text: null,
        options: {},
      },
      {
        id: 'nota',
        type: 'text',
        title: null,
        position: { x: 6, y: 0, w: 6, h: 2 },
        data: null,
        text: 'Datos de marzo',
        options: {},
      },
    ],
  },
}

describe('cuadros de mando', () => {
  it('lista, publica y crea cuadros de mando', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['dashboards.create']),
      'GET /api/v1/dashboards': () => jsonResponse([resumen]),
      'POST /api/v1/dashboards/4/publish': () =>
        jsonResponse({ ...detalle, unpublished_changes: false }),
      'POST /api/v1/dashboards': async (r) =>
        jsonResponse({ ...detalle, id: 9, ...((await r.json()) as object) }, 201),
      'GET /api/v1/datasets': () => jsonResponse([]),
      'GET /api/v1/dashboards/9': () =>
        jsonResponse({
          ...detalle,
          id: 9,
          name: 'Nuevo',
          spec: { ...detalle.spec, components: [] },
        }),
    })
    const { router } = renderApp({ path: '/cuadros' })

    const fila = (await screen.findByRole('link', { name: 'Comercial' })).closest('tr')!
    expect(within(fila).getByText('Publicado')).toBeInTheDocument()
    expect(within(fila).getByText('Cambios sin publicar')).toBeInTheDocument()

    await userEvent.click(within(fila).getByRole('button', { name: 'Acciones de Comercial' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Publicar' }))
    await waitFor(() =>
      expect(requests.some((r) => r.url.endsWith('/dashboards/4/publish'))).toBe(true),
    )

    await userEvent.click(screen.getByRole('button', { name: 'Nuevo cuadro de mando' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Nombre' }), 'Nuevo')
    await userEvent.click(screen.getByRole('button', { name: 'Crear' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/cuadros/9/editar'))
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/dashboards'))!
    expect(await post.json()).toEqual({
      name: 'Nuevo',
      description: null,
      spec: { version: 1, row_height: 60, components: [], filters: [] },
    })
    expect(await screen.findByText(/Añade componentes con el botón/)).toBeVisible()
  })

  it('el asistente propone un cuadro que se crea como borrador y se abre en el editor', async () => {
    const propuesta = {
      name: 'Ventas por provincia',
      description: 'Importe por provincia.',
      explanation: 'Un ranking por provincia.',
      spec: { ...detalle.spec, components: [detalle.spec.components![0]!] },
      issues: ['ventas: revisa el orden'],
      model: 'general',
      attempts: 1,
    }
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['dashboards.create']),
      'GET /api/v1/dashboards': () => jsonResponse([]),
      'GET /api/v1/llm/status': () =>
        jsonResponse({
          enabled: true,
          use_cases: { sql: false, dashboard: true, analysis: false },
          data: llmData(),
        }),
      'GET /api/v1/datasets': () =>
        jsonResponse([
          { id: 7, name: 'Ventas', columns: [{ name: 'importe', type: 'number' }] },
          { id: 8, name: 'Sin datos', columns: [] },
        ]),
      'POST /api/v1/assistant/dashboard': () => jsonResponse(propuesta),
      'POST /api/v1/dashboards': async (r) =>
        jsonResponse({ ...detalle, id: 9, ...((await r.json()) as object) }, 201),
      'GET /api/v1/dashboards/9': () => jsonResponse({ ...detalle, id: 9, draft: true }),
    })
    const { router } = renderApp({ path: '/cuadros' })

    await userEvent.click(await screen.findByRole('button', { name: 'Con el asistente' }))
    const dialog = await screen.findByRole('dialog', { name: 'Asistente de cuadros de mando' })
    await userEvent.click(within(dialog).getByRole('combobox', { name: /Datasets/ }))
    expect(screen.queryByRole('option', { name: 'Sin datos' })).not.toBeInTheDocument()
    await userEvent.click(await screen.findByRole('option', { name: 'Ventas' }))
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: '¿Qué debe mostrar el cuadro?' }),
      'Ventas por provincia',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Generar' }))

    expect(await within(dialog).findByText('Un ranking por provincia.')).toBeInTheDocument()
    expect(within(dialog).getByText('ventas: revisa el orden')).toBeInTheDocument()
    const lista = within(dialog).getByRole('list', { name: 'Componentes propuestos' })
    expect(within(lista).getByText('Barras')).toBeInTheDocument()
    expect(within(lista).getByText('Por provincia')).toBeInTheDocument()
    expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/dashboards'))).toBe(false)

    const nombre = within(dialog).getByRole('textbox', { name: 'Nombre' })
    expect(nombre).toHaveValue('Ventas por provincia')
    await userEvent.clear(nombre)
    await userEvent.type(nombre, 'Comercial 2027')
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Crear borrador y abrir en el editor' }),
    )
    await waitFor(() => expect(router.state.location.pathname).toBe('/cuadros/9/editar'))
    const asistente = requests.find((r) => r.url.endsWith('/assistant/dashboard'))!
    expect(await asistente.json()).toEqual({ prompt: 'Ventas por provincia', dataset_ids: [7] })
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/dashboards'))!
    expect(await post.json()).toEqual({
      name: 'Comercial 2027',
      description: 'Importe por provincia.',
      spec: propuesta.spec,
    })
  })

  it('sin permiso de creación solo ve los cuadros', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/dashboards': () => jsonResponse([{ ...resumen, permissions: ['view'] }]),
    })
    renderApp({ path: '/cuadros' })
    expect(await screen.findByRole('link', { name: 'Comercial' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Nuevo cuadro de mando' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Acciones de Comercial' })).not.toBeInTheDocument()
  })

  it('muestra los componentes con sus datos', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/dashboards/4': () => jsonResponse({ ...detalle, permissions: ['view'] }),
      'POST /api/v1/dashboards/4/components/ventas/data': () =>
        jsonResponse({
          columns: [
            { name: 'provincia', type: 'string', label: 'Provincia' },
            { name: 'm0', type: 'double', label: 'Importe' },
          ],
          rows: [
            ['Valencia', 150],
            ['Alicante', 30],
          ],
          limit: 1000,
          snapshot_finished_at: null,
        }),
    })
    renderApp({ path: '/cuadros/4' })
    const tarjeta = await screen.findByRole('region', { name: 'Por provincia' })
    expect(
      await within(tarjeta).findByRole('figure', { name: 'Gráfico: Por provincia' }),
    ).toBeInTheDocument()
    await userEvent.click(within(tarjeta).getByRole('button', { name: 'Ver como tabla' }))
    expect(within(tarjeta).getByText('Valencia')).toBeInTheDocument()
    expect(within(tarjeta).getByText('Importe')).toBeInTheDocument()
    expect(screen.getByText('Datos de marzo')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Publicar' })).not.toBeInTheDocument()
  })
})

describe('favoritos', () => {
  it('marca un cuadro con la estrella y filtra los favoritos', async () => {
    let favoritos: { object_type: string; object_id: number; name: string }[] = []
    const otro: DashboardSummary = { ...resumen, id: 5, name: 'Padrón', description: null }
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), []),
      'GET /api/v1/dashboards': () => jsonResponse([resumen, otro]),
      'GET /api/v1/favorites': () =>
        jsonResponse(
          favoritos.map((f) => ({ ...f, description: null, created_at: '2026-12-24T10:00:00Z' })),
        ),
      'PUT /api/v1/favorites/dashboard/5': () => {
        favoritos = [{ object_type: 'dashboard', object_id: 5, name: 'Padrón' }]
        return new Response(null, { status: 204 })
      },
    })
    renderApp({ path: '/cuadros' })
    const user = userEvent.setup()

    const estrella = await screen.findByRole('button', { name: 'Añadir a favoritos: Padrón' })
    expect(estrella).toHaveAttribute('aria-pressed', 'false')
    await user.click(screen.getByRole('switch', { name: 'Solo favoritos' }))
    expect(await screen.findByText(/No tienes favoritos en esta lista/)).toBeInTheDocument()
    await user.click(screen.getByRole('switch', { name: 'Solo favoritos' }))

    await user.click(await screen.findByRole('button', { name: 'Añadir a favoritos: Padrón' }))
    const marcada = await screen.findByRole('button', { name: 'Quitar de favoritos: Padrón' })
    expect(marcada).toHaveAttribute('aria-pressed', 'true')
    expect(requests.some((r) => r.method === 'PUT')).toBe(true)

    await user.click(screen.getByRole('switch', { name: 'Solo favoritos' }))
    const filas = within(screen.getByRole('table')).getAllByRole('row')
    expect(filas).toHaveLength(2) // cabecera y Padrón
    expect(screen.queryByRole('link', { name: 'Comercial' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Padrón' })).toBeInTheDocument()
  })
})
