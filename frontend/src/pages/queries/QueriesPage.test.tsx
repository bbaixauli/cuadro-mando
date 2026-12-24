import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { PreviewResult, QueryDetail } from '../../api/savedQueries'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import type { Permission } from '../../api/auth'
import { llmData } from '../../test/llm'

// CodeMirror no funciona bien en jsdom: en estas pruebas el editor es un textarea (el real se
// prueba con Playwright).
vi.mock('../../components/SqlEditor', () => ({
  SqlEditor: ({
    value,
    onChange,
    label,
    readOnly,
  }: {
    value: string
    onChange: (v: string) => void
    label: string
    readOnly?: boolean
  }) => (
    <textarea
      aria-label={label}
      value={value}
      readOnly={readOnly}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}))

const detail: QueryDetail = {
  id: 7,
  name: 'Ventas por provincia',
  description: 'Importe acumulado',
  connection: { id: 3, name: 'Ventas', engine: 'postgresql' },
  owner: { id: 9, username: 'ana', display_name: 'Ana García' },
  updated_at: '2026-12-01T10:00:00Z',
  permissions: ['view', 'edit', 'execute', 'download'],
  sql: 'SELECT provincia, importe FROM ventas WHERE importe >= :minimo',
  parameters: [
    { name: 'minimo', label: 'Importe mínimo', type: 'number', required: true, default: 0 },
  ],
  columns: [{ name: 'importe', label: 'Importe', format: 'currency:EUR' }],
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

const preview: PreviewResult = {
  columns: [
    { name: 'provincia', type: 'string', source_type: 'text' },
    { name: 'importe', type: 'decimal', source_type: 'numeric(10,2)' },
  ],
  rows: [
    ['Valencia', '1200.50'],
    ['Alicante', null],
  ],
  row_count: 2,
  truncated: true,
  limit: 2,
  duration_ms: 12,
}

function queriesApi(
  permissions: Permission[] = ['queries.create'],
  extra: Record<string, (r: Request) => Response | Promise<Response>> = {},
) {
  return {
    ...sessionHandlers(makeUser({ id: 9 }), permissions),
    'GET /api/v1/queries': () => jsonResponse([detail]),
    'GET /api/v1/queries/7': () => jsonResponse(detail),
    'GET /api/v1/connections/available': () =>
      jsonResponse([
        { id: 3, name: 'Ventas', description: null, engine: 'postgresql', default_schema: null },
      ]),
    'GET /api/v1/connections/3/schemas': () =>
      jsonResponse({
        schemas: ['public'],
        default_schema: null,
        engine: 'postgresql',
        cached_at: '2026-12-01T10:00:00Z',
      }),
    'GET /api/v1/connections/3/schemas/public/tables': () =>
      jsonResponse({
        schema_name: 'public',
        tables: [],
        truncated: false,
        cached_at: '2026-12-01T10:00:00Z',
      }),
    'GET /api/v1/llm/status': () =>
      jsonResponse({
        enabled: false,
        use_cases: { sql: false, dashboard: false, analysis: false },
        data: llmData(),
      }),
    ...extra,
  }
}

describe('consultas', () => {
  it('el asistente propone SQL, que se revisa antes de llevarlo al editor', async () => {
    const requests = mockFetch(
      queriesApi(['queries.create'], {
        'GET /api/v1/llm/status': () =>
          jsonResponse({
            enabled: true,
            use_cases: { sql: true, dashboard: false, analysis: false },
            data: llmData(),
          }),
        'GET /api/v1/connections/3/schemas/public/tables': () =>
          jsonResponse({
            schema_name: 'public',
            tables: [
              { name: 'pedidos', kind: 'table', comment: 'Pedidos de venta', columns: [] },
              { name: 'clientes', kind: 'table', comment: null, columns: [] },
            ],
            truncated: false,
            cached_at: '2026-12-01T10:00:00Z',
          }),
        'POST /api/v1/assistant/sql': () =>
          jsonResponse({
            sql: 'SELECT provincia, sum(importe) AS total FROM public.pedidos GROUP BY provincia',
            explanation: 'Suma el importe de los pedidos por provincia.',
            valid: true,
            errors: [],
            placeholders: [],
            unknown_tables: ['public.devoluciones'],
            context_truncated: false,
            model: 'sql-coder',
            truncated: false,
          }),
      }),
    )
    renderApp({ path: '/consultas/7' })

    await userEvent.click(await screen.findByRole('button', { name: 'Asistente' }))
    const dialog = await screen.findByRole('dialog', { name: 'Asistente de consultas' })
    await waitFor(() =>
      expect(within(dialog).getByRole('combobox', { name: 'Esquema' })).toHaveValue('public'),
    )
    await userEvent.click(within(dialog).getByRole('combobox', { name: /Tablas de contexto/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'pedidos — Pedidos de venta' }))
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: '¿Qué debe obtener la consulta?' }),
      'Importe por provincia',
    )
    expect(
      within(dialog).getByRole('checkbox', { name: /Modificar la consulta actual/ }),
    ).toBeChecked()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Generar' }))

    expect(
      await within(dialog).findByText('Suma el importe de los pedidos por provincia.'),
    ).toBeInTheDocument()
    expect(
      within(dialog).getByText('Usa tablas que no estaban en el contexto: public.devoluciones.'),
    ).toBeInTheDocument()
    const post = requests.find((r) => r.url.endsWith('/api/v1/assistant/sql'))
    expect(await post?.json()).toEqual({
      connection_id: 3,
      prompt: 'Importe por provincia',
      tables: [{ schema_name: 'public', name: 'pedidos' }],
      current_sql: detail.sql,
      parameters: ['minimo'],
    })
    // Hasta aceptarla, el editor conserva su SQL.
    expect(screen.getByLabelText('Sentencia SQL')).toHaveValue(detail.sql)

    await userEvent.click(within(dialog).getByRole('button', { name: 'Usar esta consulta' }))
    await waitFor(() =>
      expect(screen.getByLabelText('Sentencia SQL')).toHaveValue(
        'SELECT provincia, sum(importe) AS total FROM public.pedidos GROUP BY provincia',
      ),
    )
  })

  it('sin LLM no hay asistente', async () => {
    mockFetch(queriesApi())
    renderApp({ path: '/consultas/7' })
    await screen.findByRole('button', { name: 'Validar' })
    expect(screen.queryByRole('button', { name: 'Asistente' })).not.toBeInTheDocument()
  })

  it('lista las consultas visibles', async () => {
    mockFetch(queriesApi())
    renderApp({ path: '/consultas' })

    const fila = (await screen.findByRole('link', { name: 'Ventas por provincia' })).closest('tr')!
    expect(within(fila).getByText('Importe acumulado')).toBeInTheDocument()
    expect(within(fila).getByText('Ana García')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Nueva consulta' })).toBeInTheDocument()
  })

  it('sin permiso para crear no ofrece crear', async () => {
    mockFetch(queriesApi([], { 'GET /api/v1/queries': () => jsonResponse([]) }))
    renderApp({ path: '/consultas' })

    expect(await screen.findByText('No hay consultas que puedas ver.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Nueva consulta' })).not.toBeInTheDocument()
  })

  it('crea una consulta: valida, declara parámetros, previsualiza y guarda', async () => {
    const requests = mockFetch(
      queriesApi(['queries.create'], {
        'POST /api/v1/queries/validate': async (r) => {
          const body = (await r.json()) as { parameters: unknown[] }
          return jsonResponse({
            valid: true,
            errors: [],
            placeholders: ['minimo'],
            undeclared: body.parameters.length ? [] : ['minimo'],
            unused: [],
          })
        },
        'POST /api/v1/queries/preview': () => jsonResponse(preview),
        'POST /api/v1/queries': () => jsonResponse(detail, 201),
      }),
    )
    const { router } = renderApp({ path: '/consultas/nueva' })

    await userEvent.type(await screen.findByLabelText(/^Nombre/), 'Ventas por provincia')
    await userEvent.click(screen.getByRole('combobox', { name: 'Conexión' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Ventas' }))
    await userEvent.type(
      screen.getByLabelText('Sentencia SQL'),
      'SELECT provincia, importe FROM ventas WHERE importe >= :minimo',
    )

    await userEvent.click(screen.getByRole('button', { name: 'Validar' }))
    expect(await screen.findByText('Parámetros sin declarar: minimo')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Declarar los que faltan' }))
    expect(await screen.findByRole('tab', { name: 'Parámetros (1)' })).toBeInTheDocument()
    expect(await screen.findByText('SQL válido')).toBeInTheDocument()

    await userEvent.type(screen.getByRole('textbox', { name: 'minimo' }), '100')
    await userEvent.click(screen.getByRole('button', { name: 'Vista previa' }))
    const tabla = await screen.findByRole('table', { name: 'Vista previa' })
    expect(within(tabla).getByText('Valencia')).toBeInTheDocument()
    expect(within(tabla).getByText('nulo')).toBeInTheDocument()
    expect(screen.getByText('Hay más filas: solo se muestran las primeras 2.')).toBeInTheDocument()
    const peticion = requests.find((r) => r.url.endsWith('/queries/preview'))!
    expect(await peticion.json()).toMatchObject({
      connection_id: 3,
      values: { minimo: '100' },
      parameters: [{ name: 'minimo', type: 'string', required: true }],
      query_id: null,
    })

    // Las columnas del resultado pasan a la pestaña de columnas.
    await userEvent.click(screen.getByRole('tab', { name: 'Columnas (2)' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Etiqueta: provincia' }), 'Provincia')

    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/consultas/7'))
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/api/v1/queries'))!
    expect(await post.json()).toEqual({
      name: 'Ventas por provincia',
      description: null,
      connection_id: 3,
      sql: 'SELECT provincia, importe FROM ventas WHERE importe >= :minimo',
      parameters: [{ name: 'minimo', type: 'string', required: true }],
      columns: [
        { name: 'provincia', type: 'string', source_type: 'text', label: 'Provincia' },
        { name: 'importe', type: 'decimal', source_type: 'numeric(10,2)' },
      ],
    })
  })

  it('sobre una fuente REST la consulta es una petición en JSON', async () => {
    const requests = mockFetch(
      queriesApi(['queries.create'], {
        'GET /api/v1/connections/available': () =>
          jsonResponse([
            { id: 4, name: 'Padrón', description: null, engine: 'rest', default_schema: null },
          ]),
        'POST /api/v1/queries/validate': () =>
          jsonResponse({ valid: true, errors: [], placeholders: [], undeclared: [], unused: [] }),
      }),
    )
    renderApp({ path: '/consultas/nueva' })

    await userEvent.click(await screen.findByRole('combobox', { name: 'Conexión' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Padrón' }))

    expect(screen.getByRole('tab', { name: 'Petición' })).toBeInTheDocument()
    expect(screen.getByText('Cómo se escribe la petición')).toBeInTheDocument()
    expect(screen.queryByText('Esquema')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Petición a la fuente REST (JSON)')).toHaveTextContent(
      '"records_path": "data"',
    )

    await userEvent.click(screen.getByRole('button', { name: 'Validar' }))
    expect(await screen.findByText('Petición válida')).toBeInTheDocument()
    const body = (await requests.find((r) => r.url.endsWith('/queries/validate'))?.json()) as {
      connection_id: number
      sql: string
    }
    expect(body.connection_id).toBe(4)
    expect(JSON.parse(body.sql)).toMatchObject({ method: 'GET', format: 'json' })
  })

  it('muestra el error de la fuente en la vista previa', async () => {
    mockFetch(
      queriesApi(['queries.create'], {
        'POST /api/v1/queries/preview': () =>
          jsonResponse(
            {
              error: {
                code: 'source_error',
                message: 'Error de la base de datos de origen: relation "x" does not exist',
              },
            },
            502,
          ),
      }),
    )
    renderApp({ path: '/consultas/7' })

    await userEvent.click(await screen.findByRole('button', { name: 'Vista previa' }))
    expect(
      await screen.findByText(/relation "x" does not exist/, {}, { timeout: 6000 }),
    ).toBeInTheDocument()
  })

  it('quien solo puede ver la consulta no la modifica', async () => {
    mockFetch(
      queriesApi([], {
        'GET /api/v1/queries/7': () => jsonResponse({ ...detail, permissions: ['view'] }),
      }),
    )
    renderApp({ path: '/consultas/7' })

    expect(await screen.findByText('Solo puedes ver esta consulta.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Guardar' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Compartir' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Vista previa' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('Sentencia SQL')).toHaveAttribute('readonly')
  })

  it('comparte la consulta con un rol', async () => {
    const sharing = {
      object_type: 'query',
      object_id: 7,
      grants: [{ role_id: 1, role_name: 'Comercial', permissions: ['view'] }],
      roles: [
        { id: 1, name: 'Comercial', description: null },
        { id: 2, name: 'Dirección', description: null },
      ],
      my_permissions: ['view', 'edit', 'execute', 'download'],
    }
    const requests = mockFetch(
      queriesApi(['queries.create'], {
        'GET /api/v1/sharing/query/7': () => jsonResponse(sharing),
        'PUT /api/v1/sharing/query/7/roles/2': () =>
          jsonResponse({
            ...sharing,
            grants: [
              ...sharing.grants,
              { role_id: 2, role_name: 'Dirección', permissions: ['download'] },
            ],
          }),
      }),
    )
    renderApp({ path: '/consultas/7' })

    await userEvent.click(await screen.findByRole('button', { name: 'Compartir' }))
    const dialog = await screen.findByRole('dialog', { name: 'Compartir «Ventas por provincia»' })
    expect(await within(dialog).findByRole('checkbox', { name: 'Ver: Comercial' })).toBeChecked()

    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Compartir con otro rol' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Dirección' }))
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'Descargar: Dirección' }))

    await waitFor(() =>
      expect(within(dialog).getByRole('checkbox', { name: 'Descargar: Dirección' })).toBeChecked(),
    )
    const put = requests.find((r) => r.method === 'PUT')!
    expect(await put.json()).toEqual({ permissions: ['download'] })
  })
})
