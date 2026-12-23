import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { QueryDetail } from '../../api/savedQueries'
import type { Schedule, Snapshot } from '../../api/schedules'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

vi.mock('../../components/SqlEditor', () => ({
  SqlEditor: ({
    label,
    value,
    onChange,
  }: {
    label: string
    value: string
    onChange: (v: string) => void
  }) => <textarea aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} />,
}))

const detail: QueryDetail = {
  id: 7,
  name: 'Ventas por provincia',
  description: null,
  connection: { id: 3, name: 'Ventas', engine: 'postgresql' },
  owner: null,
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'edit', 'execute', 'download'],
  sql: 'SELECT * FROM ventas WHERE importe >= :minimo',
  parameters: [{ name: 'minimo', label: 'Importe mínimo', type: 'number', required: true }],
  columns: [],
  on_demand: false,
  on_demand_interval: 300,
  version: 1,
  retention: {
    custom: false,
    policy: { last: 3, daily: 0, weekly: 0, monthly: 0 },
    default: { last: 3, daily: 0, weekly: 0, monthly: 0 },
  },
  dataset_id: null,
}

const snapshot = (over: Partial<Snapshot>): Snapshot => ({
  id: 1,
  status: 'success',
  started_at: '2026-12-01T06:00:00Z',
  finished_at: '2026-12-01T06:00:02Z',
  duration_ms: 2500,
  row_count: 12345,
  size_bytes: 1000,
  truncated: false,
  sql_hash: null,
  parameters: null,
  query_version: 1,
  trigger: 'schedule',
  triggered_by: null,
  attempt: 1,
  error: null,
  progress_rows: null,
  ...over,
})

const schedule: Schedule = {
  cron: '0 6 * * 1-5',
  timezone: 'Europe/Madrid',
  values: { minimo: '10' },
  enabled: true,
  max_retries: 3,
  next_run_at: '2026-12-24T05:00:00Z',
  last_enqueued_at: null,
  updated_at: '2026-12-01T10:00:00Z',
}

function api(extra: Record<string, (r: Request) => Response | Promise<Response>> = {}) {
  return {
    ...sessionHandlers(makeUser({ id: 9 }), []),
    'GET /api/v1/queries/7': () => jsonResponse(detail),
    'GET /api/v1/queries/7/schedule': () => jsonResponse(null),
    'GET /api/v1/queries/7/runs': () =>
      jsonResponse([
        snapshot({
          id: 2,
          status: 'failed',
          attempt: 2,
          error: 'connection refused',
          row_count: null,
          duration_ms: null,
          trigger: 'manual',
          triggered_by: 'ana',
        }),
        snapshot({}),
      ]),
    ...extra,
  }
}

async function openTab() {
  await userEvent.click(await screen.findByRole('tab', { name: 'Planificación' }))
}

describe('planificación de consultas', () => {
  it('planifica una consulta con una frecuencia predefinida y sus valores', async () => {
    const requests = mockFetch(
      api({ 'PUT /api/v1/queries/7/schedule': () => jsonResponse(schedule) }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    expect(
      await screen.findByText('La consulta no está planificada: solo se ejecuta manualmente.'),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('combobox', { name: 'Frecuencia' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Laborables a las 6:00' }))
    expect(screen.getByRole('textbox', { name: /^Expresión cron/ })).toHaveValue('0 6 * * 1-5')
    await userEvent.type(
      within(screen.getByRole('tabpanel')).getByRole('textbox', { name: /^Importe mínimo/ }),
      '10',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Guardar planificación' }))

    expect(await screen.findByText(/^Próxima ejecución:/)).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    expect(await put.json()).toEqual({
      cron: '0 6 * * 1-5',
      timezone: null,
      enabled: true,
      max_retries: null,
      values: { minimo: '10' },
    })
  })

  it('muestra el historial y ejecuta ahora', async () => {
    let runs = 0
    const requests = mockFetch(
      api({
        'GET /api/v1/queries/7/schedule': () => jsonResponse(schedule),
        'POST /api/v1/queries/7/run': () => {
          runs += 1
          return jsonResponse(snapshot({ id: 3, status: 'queued' }), 202)
        },
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    const tabla = await screen.findByRole('table', { name: 'Historial de ejecuciones' })
    const filas = within(tabla).getAllByRole('row')
    expect(within(filas[1]!).getByText('Fallida')).toBeInTheDocument()
    expect(within(filas[1]!).getByText('connection refused')).toBeInTheDocument()
    expect(within(filas[1]!).getByText('Manual (ana)')).toBeInTheDocument()
    expect(within(filas[2]!).getByText('Correcta')).toBeInTheDocument()
    expect(within(filas[2]!).getByText('Planificada')).toBeInTheDocument()
    expect(within(filas[2]!).getByText('12.345')).toBeInTheDocument()
    expect(within(filas[2]!).getByText('2,5 s')).toBeInTheDocument()
    expect(
      within(screen.getByRole('tabpanel')).getByRole('textbox', { name: /^Importe mínimo/ }),
    ).toHaveValue('10')

    await userEvent.click(screen.getByRole('button', { name: 'Ejecutar ahora' }))
    // Pide los valores, con los de la planificación ya puestos.
    const dialogo = await screen.findByRole('dialog', { name: 'Ejecutar «Ventas por provincia»' })
    expect(within(dialogo).getByRole('textbox', { name: /^Importe mínimo/ })).toHaveValue('10')
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Ejecutar' }))
    await waitFor(() => expect(runs).toBe(1))
    expect(await screen.findByText('Ejecución en cola')).toBeInTheDocument()
    expect(await requests.find((r) => r.method === 'POST')!.json()).toEqual({
      values: { minimo: '10' },
    })
    expect(requests.filter((r) => r.url.endsWith('/runs')).length).toBeGreaterThan(1)
  })

  it('ejecuta desde la cabecera con otros valores y va al historial', async () => {
    const requests = mockFetch(
      api({
        'GET /api/v1/queries/7': () =>
          jsonResponse({
            ...detail,
            on_demand: true,
            permissions: ['view', 'execute'],
            parameters: [{ name: 'minimo', label: 'Importe mínimo', type: 'number', default: 5 }],
          }),
        'GET /api/v1/queries/7/runs': () =>
          jsonResponse([snapshot({ parameters: { minimo: '250' }, trigger: 'on_demand' })]),
        'POST /api/v1/queries/7/run': () =>
          jsonResponse(snapshot({ id: 3, status: 'queued' }), 202),
      }),
    )
    renderApp({ path: '/consultas/7' })

    await userEvent.click(await screen.findByRole('button', { name: 'Ejecutar' }))
    const dialogo = await screen.findByRole('dialog')
    expect(within(dialogo).getByText(/^Valores por defecto/)).toBeInTheDocument()
    const campo = within(dialogo).getByRole('textbox', { name: /^Importe mínimo/ })
    expect(campo).toHaveValue('5')
    await userEvent.clear(campo)
    await userEvent.type(campo, '250')
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Ejecutar' }))

    expect(await requests.find((r) => r.method === 'POST')!.json()).toEqual({
      values: { minimo: '250' },
    })
    // Tras encolarla se ve el historial, con los valores de cada ejecución.
    const tabla = await screen.findByRole('table', { name: 'Historial de ejecuciones' })
    expect(within(tabla).getByRole('columnheader', { name: 'Valores' })).toBeInTheDocument()
    expect(within(tabla).getByText('minimo=250')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Planificación' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('marca el parámetro no válido y avisa de los cambios sin guardar', async () => {
    mockFetch(
      api({
        'POST /api/v1/queries/7/run': () =>
          jsonResponse(
            {
              error: {
                code: 'invalid_parameter',
                message: 'minimo: no es un número',
                detail: { parameter: 'minimo' },
              },
            },
            422,
          ),
      }),
    )
    renderApp({ path: '/consultas/7' })

    await userEvent.type(await screen.findByRole('textbox', { name: 'Sentencia SQL' }), ' ')
    await userEvent.click(screen.getByRole('button', { name: 'Ejecutar' }))
    const dialogo = await screen.findByRole('dialog')
    expect(within(dialogo).getByText(/^Hay cambios sin guardar/)).toBeInTheDocument()
    await userEvent.type(within(dialogo).getByRole('textbox', { name: /^Importe mínimo/ }), 'x')
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Ejecutar' }))

    expect(await within(dialogo).findByText('minimo: no es un número')).toBeInTheDocument()
    expect(within(dialogo).getByRole('textbox', { name: /^Importe mínimo/ })).toHaveAttribute(
      'aria-invalid',
      'true',
    )
  })

  it('sin permiso de ejecución no aparece «Ejecutar» en la cabecera', async () => {
    mockFetch(
      api({
        'GET /api/v1/queries/7': () =>
          jsonResponse({ ...detail, permissions: ['view', 'execute'] }),
      }),
    )
    renderApp({ path: '/consultas/7' })
    expect(await screen.findByRole('tab', { name: 'Planificación' })).toBeInTheDocument()
    // Con «ejecutar» pero sin ejecución bajo demanda, no se puede lanzar.
    expect(screen.queryByRole('button', { name: 'Ejecutar' })).not.toBeInTheDocument()
  })

  it('quien solo ve la consulta no planifica ni ejecuta', async () => {
    mockFetch(
      api({
        'GET /api/v1/queries/7': () => jsonResponse({ ...detail, permissions: ['view'] }),
        'GET /api/v1/queries/7/schedule': () => jsonResponse(schedule),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    expect(await screen.findByRole('table', { name: 'Historial de ejecuciones' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Ejecutar ahora' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Guardar planificación' })).not.toBeInTheDocument()
  })

  it('configura la ejecución bajo demanda', async () => {
    const requests = mockFetch(
      api({
        'PATCH /api/v1/queries/7': () =>
          jsonResponse({ ...detail, on_demand: true, on_demand_interval: 60 }),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    await userEvent.click(
      await screen.findByRole('switch', { name: 'Permitir ejecución bajo demanda' }),
    )
    const intervalo = screen.getByRole('textbox', { name: /^Intervalo mínimo/ })
    await userEvent.clear(intervalo)
    await userEvent.type(intervalo, '60')
    await userEvent.click(screen.getByRole('button', { name: 'Aplicar' }))

    expect(await screen.findByText('Ejecución bajo demanda actualizada')).toBeInTheDocument()
    const patch = requests.find((r) => r.method === 'PATCH')!
    expect(await patch.json()).toEqual({ on_demand: true, on_demand_interval: 60 })
  })

  it('con permiso de ejecución lanza bajo demanda, ve el progreso y cancela la suya', async () => {
    let cancelled = false
    mockFetch(
      api({
        'GET /api/v1/queries/7': () =>
          jsonResponse({ ...detail, on_demand: true, permissions: ['view', 'execute'] }),
        'GET /api/v1/queries/7/runs': () =>
          jsonResponse([
            cancelled
              ? snapshot({ id: 5, status: 'cancelled', error: 'Cancelada por ana' })
              : snapshot({
                  id: 5,
                  status: 'running',
                  row_count: null,
                  duration_ms: null,
                  progress_rows: 25000,
                  trigger: 'on_demand',
                  triggered_by: 'ana',
                }),
            snapshot({ id: 4, status: 'running', row_count: null, triggered_by: 'otra' }),
          ]),
        'POST /api/v1/queries/7/runs/5/cancel': () => {
          cancelled = true
          return jsonResponse(snapshot({ id: 5, status: 'running' }), 202)
        },
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    expect(screen.queryByRole('switch', { name: 'Permitir ejecución bajo demanda' })).toBeNull()
    const tabla = await screen.findByRole('table', { name: 'Historial de ejecuciones' })
    const [, suya, ajena] = within(tabla).getAllByRole('row')
    expect(within(suya!).getByText('25.000 filas…')).toBeInTheDocument()
    expect(within(suya!).getByText('Bajo demanda (ana)')).toBeInTheDocument()
    // Solo cancela las que ha lanzado.
    expect(within(ajena!).queryByRole('button', { name: 'Cancelar' })).toBeNull()
    // Con una ejecución activa no se lanza otra.
    expect(screen.getByRole('button', { name: 'Ejecutar ahora' })).toBeDisabled()

    await userEvent.click(within(suya!).getByRole('button', { name: 'Cancelar' }))
    expect(await within(tabla).findByText('Cancelada')).toBeInTheDocument()
  })

  it('define una retención propia y muestra por qué se conserva cada resultado', async () => {
    const requests = mockFetch(
      api({
        'GET /api/v1/queries/7/runs': () =>
          jsonResponse([
            snapshot({ id: 5, retention: ['last', 'daily'] }),
            snapshot({ id: 4, retention: ['monthly'] }),
          ]),
        'PATCH /api/v1/queries/7': async (r) => {
          const body = await r.json()
          return jsonResponse({
            ...detail,
            updated_at: '2026-12-02T10:00:00Z',
            retention: { ...detail.retention, custom: true, policy: body.retention },
          })
        },
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    const historial = await screen.findByRole('table', { name: 'Historial de ejecuciones' })
    const filas = within(historial).getAllByRole('row').slice(1)
    expect(filas[0]).toHaveTextContent('ÚltimosDiaria')
    expect(filas[1]).toHaveTextContent('Mensual')

    const dias = screen.getByRole('textbox', { name: 'Días' })
    expect(dias).toBeDisabled()
    await userEvent.click(screen.getByRole('switch', { name: 'Usar la retención general' }))
    await userEvent.clear(dias)
    await userEvent.type(dias, '7')
    await userEvent.click(screen.getByRole('button', { name: 'Aplicar retención' }))

    expect(await screen.findByText('Retención actualizada')).toBeInTheDocument()
    const patch = requests.find((r) => r.method === 'PATCH')!
    expect(await patch.json()).toEqual({
      retention: { last: 3, daily: 7, weekly: 0, monthly: 0 },
    })
  })
})
