import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExportOut } from '../../api/exports'
import type { QueryDetail } from '../../api/savedQueries'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

vi.mock('../../components/SqlEditor', () => ({
  SqlEditor: ({ label }: { label: string }) => <textarea aria-label={label} />,
}))

const detail: QueryDetail = {
  id: 7,
  name: 'Ventas',
  description: null,
  connection: { id: 3, name: 'Ventas', engine: 'postgresql' },
  owner: null,
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'download'],
  sql: 'SELECT provincia, importe FROM ventas',
  parameters: [],
  columns: [{ name: 'importe', label: 'Importe' }],
  on_demand: false,
  on_demand_interval: 300,
  version: 1,
  retention: {
    custom: false,
    policy: { last: 3, daily: 0, weekly: 0, monthly: 0 },
    default: { last: 3, daily: 0, weekly: 0, monthly: 0 },
  },
  dataset_id: 11,
}

const rows = {
  columns: [
    { name: 'provincia', type: 'string', label: null },
    { name: 'importe', type: 'decimal', label: 'Importe' },
  ],
  rows: [
    ['Valencia', '1200.50'],
    ['Alicante', null],
  ],
  total: 250,
  limit: 100,
  offset: 0,
  snapshot_id: 5,
  snapshot_finished_at: '2026-12-01T06:00:00Z',
}

const queued: ExportOut = {
  id: 21,
  dataset_id: 11,
  dataset_name: 'Ventas',
  format: 'xlsx',
  status: 'queued',
  file_name: 'ventas-20261201-0600.xlsx',
  row_count: null,
  size_bytes: null,
  truncated: false,
  error: null,
  created_at: '2026-12-01T06:00:00Z',
  finished_at: null,
  expires_at: '2026-12-02T06:00:00Z',
}

function api(extra: Record<string, (r: Request) => Response | Promise<Response>> = {}) {
  return {
    ...sessionHandlers(makeUser(), []),
    'GET /api/v1/queries/7': () => jsonResponse(detail),
    'GET /api/v1/queries/7/schedule': () => jsonResponse(null),
    'GET /api/v1/queries/7/runs': () => jsonResponse([]),
    'POST /api/v1/datasets/11/query': () => jsonResponse(rows),
    ...extra,
  }
}

async function openTab() {
  await userEvent.click(await screen.findByRole('tab', { name: 'Datos' }))
}

beforeEach(() => {
  vi.stubGlobal(
    'URL',
    Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() }),
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('datos y descargas', () => {
  it('muestra las primeras filas del último snapshot y descarga un CSV al momento', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const requests = mockFetch(
      api({
        'POST /api/v1/datasets/11/export': () =>
          new Response('provincia;Importe\r\n', {
            status: 200,
            headers: {
              'Content-Type': 'text/csv',
              'Content-Disposition': 'attachment; filename="ventas-20261201-0600.csv"',
            },
          }),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    const tabla = await screen.findByRole('table', { name: 'Datos' })
    expect(within(tabla).getByRole('columnheader', { name: 'Importe' })).toBeInTheDocument()
    expect(within(tabla).getByText('Valencia')).toBeInTheDocument()
    expect(screen.getByText(/250 filas\. Se muestran las 2 primeras\./)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Descargar' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'CSV separado por «;»' }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const peticion = requests.find((r) => r.url.endsWith('/datasets/11/export'))!
    expect(await peticion.json()).toEqual({ format: 'csv', csv_delimiter: ';' })
  })

  it('una exportación grande se prepara en segundo plano y avisa al terminar', async () => {
    let ready = false
    mockFetch(
      api({
        'POST /api/v1/datasets/11/export': () => jsonResponse(queued, 202),
        'GET /api/v1/exports': () =>
          jsonResponse([ready ? { ...queued, status: 'success', row_count: 250000 } : queued]),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    await userEvent.click(await screen.findByRole('button', { name: 'Descargar' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Excel (.xlsx)' }))
    expect(await screen.findByText('Preparando la exportación')).toBeInTheDocument()

    ready = true
    const enlace = await screen.findByRole(
      'link',
      { name: 'Descargar ventas-20261201-0600.xlsx' },
      { timeout: 5000 },
    )
    expect(enlace).toHaveAttribute('href', '/api/v1/exports/21/file')
  })

  it('sin permiso de descarga no se ofrece descargar; sin snapshot avisa', async () => {
    mockFetch(
      api({
        'GET /api/v1/queries/7': () => jsonResponse({ ...detail, permissions: ['view'] }),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()
    expect(await screen.findByRole('table', { name: 'Datos' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Descargar' })).not.toBeInTheDocument()
  })

  it('con agregación obligatoria explica que solo puede ver datos agregados', async () => {
    mockFetch(
      api({
        'POST /api/v1/datasets/11/query': () =>
          jsonResponse(
            {
              error: {
                code: 'data_policy',
                message: 'Solo puedes consultar datos agregados (por: provincia)',
              },
            },
            403,
          ),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()
    expect(await screen.findByText(/Solo puedes ver estos datos agregados/)).toBeInTheDocument()
  })

  it('sin datos todavía', async () => {
    mockFetch(api({ 'GET /api/v1/queries/7': () => jsonResponse({ ...detail, dataset_id: null }) }))
    renderApp({ path: '/consultas/7' })
    await openTab()
    expect(await screen.findByText(/Todavía no hay datos/)).toBeInTheDocument()
  })

  it('lista mis exportaciones', async () => {
    mockFetch(
      api({
        'GET /api/v1/exports': () =>
          jsonResponse([{ ...queued, status: 'success', row_count: 250000 }]),
      }),
    )
    renderApp({ path: '/exportaciones' })
    const tabla = await screen.findByRole('table', { name: 'Mis exportaciones' })
    expect(within(tabla).getByRole('link', { name: 'ventas-20261201-0600.xlsx' })).toHaveAttribute(
      'href',
      '/api/v1/exports/21/file',
    )
    expect(within(tabla).getByText('250.000')).toBeInTheDocument()
  })

  it('permite ver y descargar un resultado anterior de los que se conservan', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const snap = (id: number, started_at: string, retention: string[], row_count: number) => ({
      id,
      status: 'success',
      started_at,
      finished_at: started_at,
      duration_ms: 100,
      row_count,
      size_bytes: 10,
      truncated: false,
      sql_hash: null,
      parameters: null,
      query_version: 1,
      trigger: 'schedule',
      triggered_by: null,
      attempt: 1,
      error: null,
      retention,
    })
    const requests = mockFetch(
      api({
        'GET /api/v1/datasets/11/snapshots': () =>
          jsonResponse([
            snap(5, '2026-12-01T06:00:00Z', ['last', 'daily'], 250),
            snap(3, '2026-11-30T06:00:00Z', ['monthly'], 240),
          ]),
        'POST /api/v1/datasets/11/export': () =>
          new Response('{}', {
            status: 200,
            headers: { 'Content-Disposition': 'attachment; filename="ventas.json"' },
          }),
      }),
    )
    renderApp({ path: '/consultas/7' })
    await openTab()

    await userEvent.click(await screen.findByRole('combobox', { name: 'Resultado' }))
    await userEvent.click(await screen.findByRole('option', { name: /240 filas · Mensual/ }))

    expect(await screen.findByText(/Estás viendo un resultado anterior/)).toBeInTheDocument()
    await waitFor(() =>
      expect(requests.some((r) => r.url.includes('/datasets/11/query?snapshot_id=3'))).toBe(true),
    )
    // El análisis con el LLM no se ofrece sobre resultados anteriores.
    expect(screen.queryByRole('button', { name: /Analizar/ })).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Descargar' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'JSON' }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    expect(requests.some((r) => r.url.endsWith('/datasets/11/export?snapshot_id=3'))).toBe(true)
  })
})
