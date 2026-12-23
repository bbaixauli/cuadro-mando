import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { QueryDetail } from '../../api/savedQueries'
import type { Security } from '../../api/security'
import { parseAttributes, formatAttributes } from '../admin/attributes'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import { llmData } from '../../test/llm'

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
  permissions: ['view', 'edit', 'execute', 'download'],
  sql: 'SELECT provincia, importe FROM ventas',
  parameters: [],
  columns: [],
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

const security: Security = {
  row_security: false,
  exempt_role_ids: [],
  rules: [{ id: 1, role_id: 2, column: 'provincia', source: 'attribute', attribute: 'provincia' }],
  columns: [
    { name: 'provincia', type: 'string' },
    { name: 'importe', type: 'decimal', label: 'Importe' },
  ],
  attributes: ['username', 'email', 'display_name', 'provincia'],
  aggregation_rules: [],
  tables: [{ id: 5, name: 'Mapa', columns: ['usuario', 'provincia'] }],
  llm: { allowed: null, masked_columns: [], effective: false, default: false, policy: 'strict' },
}

const sharing = {
  object_type: 'query',
  object_id: 7,
  grants: [],
  roles: [
    { id: 1, name: 'Dirección', description: null },
    { id: 2, name: 'Comerciales', description: null },
  ],
  my_permissions: ['view', 'edit', 'execute', 'download'],
}

describe('seguridad de fila', () => {
  it('activa la seguridad, añade una regla de valores fijos y un rol exento', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () => jsonResponse(security),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
      'PUT /api/v1/datasets/11/security': async (r) =>
        jsonResponse({ ...security, ...(await r.json()) }),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))

    await userEvent.click(
      await screen.findByRole('switch', { name: 'Activar la seguridad de fila' }),
    )
    const reglas = screen.getByRole('table', { name: 'Reglas de fila' })
    expect(within(reglas).getByRole('combobox', { name: 'Rol de la regla 1' })).toHaveValue(
      'Comerciales',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Añadir regla' }))
    await userEvent.click(within(reglas).getByRole('combobox', { name: 'Columna de la regla 2' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Importe' }))
    await userEvent.click(within(reglas).getAllByText('Valores fijos')[1]!)
    await userEvent.type(
      within(reglas).getByRole('combobox', { name: 'Valores de la regla 2' }),
      '100{enter}200{enter}',
    )
    await userEvent.click(screen.getByRole('combobox', { name: /^Roles exentos/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Dirección' }))
    await userEvent.click(screen.getByRole('button', { name: 'Añadir regla de agregación' }))
    const agregacion = screen.getByRole('table', { name: 'Reglas de agregación' })
    await userEvent.click(
      within(agregacion).getByRole('combobox', { name: 'Columnas de la regla de agregación 1' }),
    )
    await userEvent.click(await screen.findByRole('option', { name: 'provincia' }))
    await userEvent.type(
      within(agregacion).getByRole('textbox', {
        name: 'Tamaño mínimo de la regla de agregación 1',
      }),
      '5',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Guardar seguridad' }))

    expect(await screen.findByText('Seguridad guardada')).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    expect(await put.json()).toEqual({
      row_security: true,
      exempt_role_ids: [1],
      rules: [
        { role_id: 2, column: 'provincia', source: 'attribute', attribute: 'provincia' },
        {
          role_id: null,
          column: 'importe',
          source: 'fixed',
          attribute: null,
          values: ['100', '200'],
          table_id: null,
          table_match_column: null,
          table_value_column: null,
        },
      ],
      aggregation_rules: [{ role_id: null, group_by: ['provincia'], min_group_size: 5 }],
    })
  })

  it('configura una regla con tabla de mapeo', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () => jsonResponse({ ...security, rules: [] }),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
      'PUT /api/v1/datasets/11/security': async (r) =>
        jsonResponse({ ...security, ...(await r.json()) }),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Añadir regla' }))
    const reglas = screen.getByRole('table', { name: 'Reglas de fila' })
    await userEvent.click(within(reglas).getByRole('combobox', { name: 'Columna de la regla 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'provincia' }))
    await userEvent.click(within(reglas).getByText('Tabla de mapeo'))
    await userEvent.click(within(reglas).getByRole('combobox', { name: 'Tabla de la regla 1' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Mapa' }))
    await userEvent.click(
      within(reglas).getByRole('combobox', {
        name: 'Columna del usuario en la tabla de la regla 1',
      }),
    )
    await userEvent.click(await screen.findByRole('option', { name: 'usuario' }))
    await userEvent.click(
      within(reglas).getByRole('combobox', { name: 'Columna de valores de la regla 1' }),
    )
    await userEvent.click(await screen.findByRole('option', { name: 'provincia' }))
    await userEvent.click(screen.getByRole('button', { name: 'Guardar seguridad' }))

    expect(await screen.findByText('Seguridad guardada')).toBeInTheDocument()
    const put = requests.find((r) => r.method === 'PUT')!
    expect((await put.json()).rules).toEqual([
      {
        role_id: null,
        column: 'provincia',
        source: 'table',
        attribute: 'username',
        values: null,
        table_id: 5,
        table_match_column: 'usuario',
        table_value_column: 'provincia',
      },
    ])
  })

  it('permite el envío al LLM con columnas enmascaradas', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () => jsonResponse(security),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
      'GET /api/v1/llm/status': () =>
        jsonResponse({
          enabled: true,
          use_cases: { sql: true, dashboard: true, analysis: true },
          data: llmData(),
        }),
      'PUT /api/v1/datasets/11/security/llm': async (r) =>
        jsonResponse({ ...security, llm: await r.json() }),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))

    expect(await screen.findByText(/Política de datos estricta/)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Según la política (no)' })).toBeChecked()
    expect(screen.getByRole('combobox', { name: /Columnas enmascaradas/ })).toBeDisabled()
    await userEvent.click(screen.getByRole('radio', { name: 'Permitir' }))
    await userEvent.click(screen.getByRole('combobox', { name: /Columnas enmascaradas/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Importe' }))
    await userEvent.click(screen.getByRole('button', { name: 'Guardar envío al LLM' }))

    expect(await screen.findByText('Envío al LLM guardado')).toBeInTheDocument()
    const put = requests.find((r) => r.url.endsWith('/security/llm'))!
    expect(await put.json()).toEqual({ allowed: true, masked_columns: ['importe'] })
  })

  it('con un LLM local, lo no decidido se envía y se puede volver a la política', async () => {
    const requests = mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () =>
        jsonResponse({
          ...security,
          llm: {
            allowed: false,
            masked_columns: [],
            effective: false,
            default: true,
            policy: 'local',
          },
        }),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
      'GET /api/v1/llm/status': () =>
        jsonResponse({
          enabled: true,
          use_cases: { sql: true, dashboard: true, analysis: true },
          data: llmData('local'),
        }),
      'PUT /api/v1/datasets/11/security/llm': async (r) =>
        jsonResponse({ ...security, llm: await r.json() }),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))

    expect(await screen.findByText(/El LLM es local/)).toBeInTheDocument()
    expect(screen.getByText(/una muestra de hasta 100 filas/)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'No permitir' })).toBeChecked()
    await userEvent.click(screen.getByRole('radio', { name: 'Según la política (sí)' }))
    await userEvent.click(screen.getByRole('button', { name: 'Guardar envío al LLM' }))

    expect(await screen.findByText('Envío al LLM guardado')).toBeInTheDocument()
    const put = requests.find((r) => r.url.endsWith('/security/llm'))!
    expect(await put.json()).toEqual({ allowed: null, masked_columns: [] })
  })

  it('sin LLM activado no se ofrece el envío', async () => {
    mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () => jsonResponse(security),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))
    await screen.findByRole('button', { name: 'Guardar seguridad' })
    expect(screen.queryByText('Envío al LLM')).not.toBeInTheDocument()
  })

  it('sin reglas avisa de que nadie verá datos', async () => {
    mockFetch({
      ...sessionHandlers(makeUser(), ['queries.create']),
      'GET /api/v1/queries/7': () => jsonResponse(detail),
      'GET /api/v1/datasets/11/security': () =>
        jsonResponse({ ...security, row_security: true, rules: [] }),
      'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
    })
    renderApp({ path: '/consultas/7' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Seguridad' }))
    expect(await screen.findByText(/nadie salvo los exentos/)).toBeInTheDocument()
  })

  it('quien no edita la consulta no ve la pestaña', async () => {
    mockFetch({
      ...sessionHandlers(makeUser(), []),
      'GET /api/v1/queries/7': () => jsonResponse({ ...detail, permissions: ['view'] }),
    })
    renderApp({ path: '/consultas/7' })
    await screen.findByRole('tab', { name: 'Datos' })
    expect(screen.queryByRole('tab', { name: 'Seguridad' })).not.toBeInTheDocument()
  })
})

describe('atributos de usuario como texto', () => {
  it('se leen y se escriben', () => {
    const texto = 'provincia=Valencia, Alicante\ncentro = C1\n\nvacio='
    expect(parseAttributes(texto)).toEqual({
      provincia: ['Valencia', 'Alicante'],
      centro: ['C1'],
      vacio: [],
    })
    expect(formatAttributes({ provincia: ['Valencia', 'Alicante'] })).toBe(
      'provincia=Valencia, Alicante',
    )
    expect(formatAttributes(null)).toBe('')
  })
})
