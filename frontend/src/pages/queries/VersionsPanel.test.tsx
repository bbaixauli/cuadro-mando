import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { QueryDetail, QueryVersionDetail, QueryVersionSummary } from '../../api/savedQueries'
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

const SQL_V1 = 'SELECT provincia, importe\nFROM ventas\nWHERE importe >= :minimo'
const SQL_V2 = 'SELECT provincia, importe\nFROM ventas\nWHERE importe > :minimo'

const detail = (over: Partial<QueryDetail> = {}): QueryDetail => ({
  id: 7,
  name: 'Ventas',
  description: 'Solo mayores',
  connection: { id: 3, name: 'Almacén', engine: 'postgresql' },
  owner: null,
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'edit', 'execute', 'download'],
  sql: SQL_V2,
  parameters: [{ name: 'minimo', type: 'number', required: false }],
  columns: [],
  on_demand: false,
  on_demand_interval: 300,
  version: 2,
  retention: {
    custom: false,
    policy: { last: 3, daily: 0, weekly: 0, monthly: 0 },
    default: { last: 3, daily: 0, weekly: 0, monthly: 0 },
  },
  dataset_id: null,
  ...over,
})

const summaries: QueryVersionSummary[] = [
  {
    version: 2,
    created_at: '2026-12-02T09:00:00Z',
    created_by: 'ana',
    restored_from: null,
    changes: ['description', 'sql'],
    current: true,
  },
  {
    version: 1,
    created_at: '2026-12-01T09:00:00Z',
    created_by: 'luis',
    restored_from: null,
    changes: [],
    current: false,
  },
]

const version = (n: number): QueryVersionDetail => ({
  ...summaries.find((s) => s.version === n)!,
  name: 'Ventas',
  description: n === 2 ? 'Solo mayores' : null,
  connection: { id: 3, name: 'Almacén', exists: true },
  sql: n === 2 ? SQL_V2 : SQL_V1,
  parameters: [{ name: 'minimo', type: 'number' }],
  columns: [],
})

function handlers(permissions: QueryDetail['permissions'] = detail().permissions) {
  return {
    ...sessionHandlers(makeUser(), ['queries.create']),
    'GET /api/v1/queries/7': () => jsonResponse(detail({ permissions })),
    'GET /api/v1/queries/7/versions': () => jsonResponse(summaries),
    'GET /api/v1/queries/7/versions/2': () => jsonResponse(version(2)),
    'GET /api/v1/queries/7/versions/1': () => jsonResponse(version(1)),
  }
}

describe('historial de versiones', () => {
  it('muestra las versiones y los cambios de la última respecto a la anterior', async () => {
    mockFetch(handlers())
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Historial' }))

    const tabla = await screen.findByRole('table', { name: 'Versiones' })
    const filas = within(tabla).getAllByRole('row').slice(1)
    expect(filas).toHaveLength(2)
    expect(filas[0]).toHaveTextContent('v2')
    expect(filas[0]).toHaveTextContent('actual')
    expect(filas[0]).toHaveTextContent('Descripción, SQL')
    expect(filas[1]).toHaveTextContent('Creación')

    expect(await screen.findByLabelText('Línea quitada')).toHaveTextContent(
      'WHERE importe >= :minimo',
    )
    expect(screen.getAllByLabelText('Línea añadida').map((l) => l.textContent)).toEqual([
      '+ Solo mayores',
      '+ WHERE importe > :minimo',
    ])
    // La versión actual no se restaura.
    expect(screen.queryByRole('button', { name: /Restaurar/ })).not.toBeInTheDocument()
  })

  it('restaura una versión anterior y carga su definición en el formulario', async () => {
    const restored = detail({ version: 3, sql: SQL_V1, description: null })
    const requests = mockFetch({
      ...handlers(),
      'POST /api/v1/queries/7/versions/1/restore': () => jsonResponse(restored),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Historial' }))
    const tabla = await screen.findByRole('table', { name: 'Versiones' })
    await userEvent.click(within(tabla).getByText('v1'))

    await userEvent.click(await screen.findByRole('button', { name: 'Restaurar la v1' }))
    const dialogo = await screen.findByRole('dialog', { name: 'Restaurar la versión 1' })
    expect(dialogo).toHaveTextContent('Se creará la versión 3')
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Restaurar' }))

    expect(await screen.findByText('Versión 1 restaurada como versión 3')).toBeInTheDocument()
    expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/versions/1/restore'))).toBe(
      true,
    )
    await userEvent.click(screen.getByRole('tab', { name: 'SQL' }))
    expect(screen.getByLabelText('Sentencia SQL')).toHaveValue(SQL_V1)
  })

  it('quien solo ve la consulta no puede restaurar', async () => {
    mockFetch(handlers(['view']))
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Historial' }))
    const tabla = await screen.findByRole('table', { name: 'Versiones' })
    await userEvent.click(within(tabla).getByText('v1'))
    expect(await screen.findByText('Cambios de la v1')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Restaurar/ })).not.toBeInTheDocument()
  })
})
