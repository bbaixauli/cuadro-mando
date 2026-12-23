import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { DashboardDetail } from '../../api/dashboards'
import { jsonResponse, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import { llmData } from '../../test/llm'

vi.mock('../../charts/EChart', () => ({
  EChart: ({ label }: { label: string }) => <figure aria-label={label} />,
}))

const data = { dataset_id: 7, dimensions: [], measures: [{ func: 'count' }] }

const cuadro = {
  id: 5,
  name: 'Comercial',
  description: null,
  owner: null,
  updated_at: '2026-12-01T10:00:00Z',
  published_at: '2026-12-01T10:00:00Z',
  unpublished_changes: false,
  permissions: ['view'],
  draft: false,
  revision: 2,
  spec: {
    version: 1,
    row_height: 60,
    components: [
      { id: 'total', type: 'kpi', title: 'Total', position: { x: 0, y: 0, w: 3, h: 3 }, data },
      { id: 'otro', type: 'kpi', title: 'Otro', position: { x: 3, y: 0, w: 3, h: 3 }, data },
    ],
    filters: [
      {
        id: 'periodo',
        label: 'Periodo',
        type: 'date_range',
        targets: [
          { component_id: 'total', column: 'fecha' },
          { component_id: 'otro', column: 'fecha' },
        ],
        default: { preset: 'this_year' },
      },
      {
        id: 'zona',
        label: 'Provincia',
        type: 'values',
        targets: [{ component_id: 'total', column: 'provincia' }],
        source: { dataset_id: 7, column: 'provincia' },
      },
      {
        id: 'importe',
        label: 'Importe',
        type: 'number_range',
        targets: [{ component_id: 'total', column: 'importe' }],
      },
    ],
  },
} as unknown as DashboardDetail

const resultado = {
  columns: [{ name: 'm0', type: 'integer', label: 'Ventas' }],
  rows: [[3]],
  limit: 1000,
  snapshot_finished_at: null,
}

/** Valores enviados en la última petición de datos de cada componente. */
async function ultimos(requests: Request[], componente: string) {
  const r = requests.filter((x) => x.url.includes(`/components/${componente}/data`)).at(-1)
  return ((await r!.clone().json()) as { values: unknown }).values
}

describe('visor de cuadros de mando: filtros globales', () => {
  it('analiza el cuadro con el LLM con los filtros actuales', async () => {
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/dashboards/5': () => jsonResponse(cuadro),
      'GET /api/v1/llm/status': () =>
        jsonResponse({
          enabled: true,
          use_cases: { sql: false, dashboard: false, analysis: true },
          data: llmData(),
        }),
      'POST /api/v1/dashboards/5/components/total/data': () => jsonResponse(resultado),
      'POST /api/v1/dashboards/5/components/otro/data': () => jsonResponse(resultado),
      'GET /api/v1/dashboards/5/filters/zona/values': () =>
        jsonResponse({ options: [], value_type: 'string', truncated: false }),
      'POST /api/v1/assistant/analysis/dashboards/5': () =>
        jsonResponse({
          analysis: '## Resumen\n\nEl **Sur** concentra las ventas.',
          model: 'analista',
          truncated: false,
          sent: {
            rows: 2,
            columns: ['Total'],
            masked: ['importe'],
            sample_rows: 0,
            notes: [],
            skipped: ['Otro'],
          },
        }),
    })
    renderApp({ path: '/cuadros/5?f.zona=%5B%22Sur%22%5D' })

    await userEvent.click(await screen.findByRole('button', { name: 'Analizar con LLM' }))
    const dialog = await screen.findByRole('dialog', { name: 'Análisis con LLM: Comercial' })
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: 'Pregunta (opcional)' }),
      '¿Qué destaca?',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Analizar' }))

    expect(await within(dialog).findByRole('heading', { name: 'Resumen' })).toBeInTheDocument()
    expect(within(dialog).getByText('Sur')).toBeInTheDocument()
    expect(within(dialog).getByText('Columnas enmascaradas, no enviadas: importe')).toBeVisible()
    expect(within(dialog).getByText('Componentes no incluidos: Otro')).toBeVisible()
    const post = requests.find((r) => r.url.includes('/assistant/analysis/dashboards/5'))!
    expect(post.url).toContain('draft=false')
    expect(await post.json()).toEqual({
      question: '¿Qué destaca?',
      values: { periodo: { preset: 'this_year' }, zona: ['Sur'], importe: null },
    })
  })

  it('aplica los valores iniciales y los cambios solo a los componentes enlazados', async () => {
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/dashboards/5': () => jsonResponse(cuadro),
      'POST /api/v1/dashboards/5/components/total/data': () => jsonResponse(resultado),
      'POST /api/v1/dashboards/5/components/otro/data': () => jsonResponse(resultado),
      'GET /api/v1/dashboards/5/filters/zona/values': (r) => {
        const q = new URL(r.url).searchParams.get('q') ?? ''
        const todas = ['Alicante', 'Castellón', 'Valencia']
        return jsonResponse({
          options: todas
            .filter((v) => v.toLowerCase().includes(q.toLowerCase()))
            .map((value) => ({ value, label: null })),
          value_type: 'string',
          truncated: false,
        })
      },
    })
    renderApp({ path: '/cuadros/5' })
    const barra = await screen.findByRole('region', { name: 'Filtros' })

    // Iniciales: cada componente recibe los filtros que le afectan.
    await waitFor(async () =>
      expect(await ultimos(requests, 'total')).toEqual({
        periodo: { preset: 'this_year' },
        zona: null,
        importe: null,
      }),
    )
    expect(await ultimos(requests, 'otro')).toEqual({ periodo: { preset: 'this_year' } })
    expect(within(barra).getByText(/^Del \d/)).toBeInTheDocument()
    expect(within(barra).queryByRole('button', { name: 'Restablecer' })).toBeNull()

    // Lista de valores con búsqueda en el servidor.
    const otroAntes = requests.filter((x) => x.url.includes('/otro/data')).length
    await userEvent.type(within(barra).getByRole('combobox', { name: 'Provincia' }), 'va')
    await waitFor(() => expect(requests.some((r) => r.url.includes('q=va'))).toBe(true))
    expect(screen.queryByRole('option', { name: 'Alicante' })).toBeNull()
    await userEvent.click(await screen.findByRole('option', { name: 'Valencia' }))
    await waitFor(async () =>
      expect(await ultimos(requests, 'total')).toMatchObject({ zona: ['Valencia'] }),
    )

    // Rango numérico: se aplica con Intro.
    const minimo = within(barra).getByRole('textbox', { name: 'Importe: mínimo' })
    await userEvent.type(minimo, '100{Enter}')
    await waitFor(async () =>
      expect(await ultimos(requests, 'total')).toMatchObject({ importe: { min: 100, max: null } }),
    )

    // Cambiar la provincia y el importe no repite los datos del componente no enlazado.
    expect(requests.filter((x) => x.url.includes('/otro/data'))).toHaveLength(otroAntes)

    // Periodo personalizado: parte del intervalo del atajo.
    await userEvent.click(within(barra).getByRole('combobox', { name: 'Periodo' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Personalizado' }))
    const hasta = within(barra).getByLabelText('Periodo: hasta')
    await userEvent.clear(hasta)
    await userEvent.type(hasta, '2026-03-31')
    await waitFor(async () =>
      expect(await ultimos(requests, 'otro')).toEqual({
        periodo: { from: `${new Date().getFullYear()}-01-01`, to: '2026-03-31' },
      }),
    )

    await userEvent.click(within(barra).getByRole('button', { name: 'Restablecer' }))
    await waitFor(async () =>
      expect(await ultimos(requests, 'total')).toEqual({
        periodo: { preset: 'this_year' },
        zona: null,
        importe: null,
      }),
    )
    expect(within(barra).getByRole('textbox', { name: 'Importe: mínimo' })).toHaveValue('')
  })

  it('lee y guarda los filtros en la URL, descarga los datos y los actualiza', async () => {
    const createObjectURL = vi.fn(() => 'blob:x')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }))
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/dashboards/5': () => jsonResponse(cuadro),
      'GET /api/v1/datasets': () =>
        jsonResponse([{ id: 7, name: 'Ventas', columns: [], permissions: ['view', 'download'] }]),
      'POST /api/v1/dashboards/5/components/total/data': () =>
        jsonResponse({ ...resultado, snapshot_finished_at: '2026-12-20T08:30:00Z' }),
      'POST /api/v1/dashboards/5/components/otro/data': () =>
        jsonResponse({ ...resultado, snapshot_finished_at: '2026-12-20T08:30:00Z' }),
      'GET /api/v1/dashboards/5/filters/zona/values': () =>
        jsonResponse({ options: [], value_type: 'string', truncated: false }),
      'POST /api/v1/dashboards/5/components/total/export': () =>
        new Response('Ventas\r\n3\r\n', {
          headers: { 'Content-Disposition': 'attachment; filename="comercial-total.csv"' },
        }),
    })
    const { router } = renderApp({ path: '/cuadros/5?f.zona=%5B%22Sur%22%5D&f.periodo=null' })

    // Los valores salen de la URL.
    await waitFor(async () =>
      expect(await ultimos(requests, 'total')).toEqual({
        periodo: null,
        zona: ['Sur'],
        importe: null,
      }),
    )
    const barra = await screen.findByRole('region', { name: 'Filtros' })
    expect(within(barra).getByRole('combobox', { name: 'Periodo' })).toHaveValue('Todas las fechas')
    expect(await screen.findByText(/^Datos del 20\/12\/26/)).toBeInTheDocument()

    // Cambiar un filtro actualiza la URL (para compartir) y restablecer la limpia.
    await userEvent.type(
      within(barra).getByRole('textbox', { name: 'Importe: mínimo' }),
      '5{Enter}',
    )
    await waitFor(() =>
      expect(new URLSearchParams(router.state.location.search).get('f.importe')).toBe(
        '{"min":5,"max":null}',
      ),
    )
    await userEvent.click(within(barra).getByRole('button', { name: 'Restablecer' }))
    await waitFor(() => expect(router.state.location.search).toBe(''))

    // Descarga con los filtros aplicados.
    await userEvent.click(
      await screen.findByRole('button', { name: 'Descargar los datos de Total' }),
    )
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Excel' }))
    await waitFor(() => expect(createObjectURL).toHaveBeenCalled())
    const exportacion = requests.find((r) => r.url.includes('/total/export'))!
    expect(await exportacion.json()).toEqual({
      values: { periodo: { preset: 'this_year' }, zona: null, importe: null },
      format: 'xlsx',
      csv_delimiter: ',',
    })

    // Actualizar vuelve a pedir los datos; la actualización automática queda en la URL.
    const antes = requests.filter((r) => r.url.includes('/data')).length
    await userEvent.click(screen.getByRole('button', { name: 'Actualizar los datos' }))
    await waitFor(() =>
      expect(requests.filter((r) => r.url.includes('/data')).length).toBeGreaterThan(antes),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Actualización automática' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Cada 5 minutos' }))
    await waitFor(() => expect(router.state.location.search).toBe('?actualizar=5'))
    expect(screen.getByRole('button', { name: 'Actualización automática' })).toHaveTextContent(
      'Cada 5 minutos',
    )
    expect(screen.getByRole('button', { name: 'Pantalla completa' })).toBeInTheDocument()
  })
})
