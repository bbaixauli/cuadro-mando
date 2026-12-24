import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Connection, Credential, DiagnosisStep, Server } from '../../api/connections'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'
import { llmData } from '../../test/llm'

const server: Server = {
  id: 1,
  name: 'Ventas PG',
  description: null,
  engine: 'postgresql',
  host: 'pg.example.org',
  port: 5432,
  database: 'ventas',
  use_sid: false,
  tls_mode: 'require',
  ca_cert: null,
  insecure: true,
  connection_count: 1,
  updated_at: '2026-12-01T10:00:00Z',
}

const credential: Credential = {
  id: 2,
  name: 'Lectura',
  description: null,
  kind: 'password',
  username: 'lector',
  connection_count: 1,
  target_count: 0,
  needs_rotation: false,
  updated_at: '2026-12-01T10:00:00Z',
}

const connection: Connection = {
  id: 3,
  name: 'Ventas',
  description: 'Datos comerciales',
  server: {
    id: 1,
    name: 'Ventas PG',
    engine: 'postgresql',
    host: 'pg.example.org',
    port: 5432,
    database: 'ventas',
    tls_mode: 'require',
  },
  credential: { id: 2, name: 'Lectura', username: 'lector' },
  default_schema: 'public',
  is_active: true,
  max_concurrency: null,
  query_timeout_seconds: 120,
  max_rows: null,
  updated_at: '2026-12-01T10:00:00Z',
}

function step(
  key: string,
  title: string,
  status: DiagnosisStep['status'],
  message: string,
  code: string | null = null,
  hint: string | null = null,
): DiagnosisStep {
  return { key, title, status, message, code, hint, duration_ms: 3, detail: {} }
}

function connectionsApi(extra: Record<string, (r: Request) => Response | Promise<Response>> = {}) {
  return {
    ...sessionHandlers(makeUser({ id: 9 }), ['connections.manage']),
    'GET /api/v1/db-servers': () => jsonResponse([server]),
    'GET /api/v1/db-credentials': () => jsonResponse([credential]),
    'GET /api/v1/connections': () => jsonResponse([connection]),
    'GET /api/v1/delivery-targets': () => jsonResponse([]),
    'GET /api/v1/llm/status': () =>
      jsonResponse({
        enabled: false,
        use_cases: { sql: false, dashboard: false, analysis: false },
        data: llmData(),
      }),
    ...extra,
  }
}

describe('conexiones', () => {
  it('prueba el LLM solo si está activado', async () => {
    mockFetch(
      connectionsApi({
        'GET /api/v1/llm/status': () =>
          jsonResponse({
            enabled: true,
            use_cases: { sql: true, dashboard: true, analysis: true },
            data: llmData(),
          }),
        'POST /api/v1/llm/test': () =>
          jsonResponse({
            ok: true,
            steps: [step('api', 'API', 'ok', 'API compatible con OpenAI')],
            model: 'general-2026',
            reply: 'OK',
            duration_ms: 420,
            prompt_tokens: 20,
            completion_tokens: 1,
            total_tokens: 21,
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Probar LLM' }))
    const dialog = await screen.findByRole('dialog', { name: 'Probar LLM' })
    expect(await within(dialog).findByText('El LLM responde')).toBeInTheDocument()
    expect(within(dialog).getByText('Modelo general-2026 · 420 ms · 21 tokens')).toBeInTheDocument()
    expect(within(dialog).getByText('API compatible con OpenAI')).toBeInTheDocument()
  })

  it('muestra el paso del LLM que falla con su pista', async () => {
    mockFetch(
      connectionsApi({
        'GET /api/v1/llm/status': () =>
          jsonResponse({
            enabled: true,
            use_cases: { sql: true, dashboard: true, analysis: true },
            data: llmData(),
          }),
        'POST /api/v1/llm/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 30,
            steps: [
              step('config', 'Configuración', 'ok', 'http://litellm:4000, modelo general'),
              step(
                'api',
                'API',
                'failed',
                'El LLM ha rechazado la petición (401). Invalid key',
                'LLM-401',
                'Revisa CM_LLM__API_KEY.',
              ),
              step('chat', 'Respuesta de general', 'skipped', ''),
            ],
            model: null,
            reply: null,
            prompt_tokens: null,
            completion_tokens: null,
            total_tokens: null,
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Probar LLM' }))
    const dialog = await screen.findByRole('dialog', { name: 'Probar LLM' })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Invalid key')
    const api = within(dialog).getAllByRole('listitem')[1]
    expect(api).toHaveTextContent('LLM-401')
    expect(api).toHaveTextContent('Revisa CM_LLM__API_KEY.')
  })

  it('sin LLM activado no hay botón de prueba', async () => {
    mockFetch(connectionsApi())
    renderApp({ path: '/admin/conexiones' })
    await screen.findByText('Datos comerciales')
    expect(screen.queryByRole('button', { name: 'Probar LLM' })).not.toBeInTheDocument()
  })

  it('lista conexiones, servidores y credenciales', async () => {
    mockFetch(connectionsApi())
    renderApp({ path: '/admin/conexiones' })

    const fila = (await screen.findByText('Datos comerciales')).closest('tr')!
    expect(within(fila).getByText(/pg\.example\.org:5432\/ventas/)).toBeInTheDocument()
    expect(within(fila).getByText('(lector)')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('tab', { name: 'Servidores' }))
    const servidor = (await screen.findByText('pg.example.org:5432/ventas')).closest('tr')!
    expect(within(servidor).getByText('Inseguro')).toBeInTheDocument()
    expect(within(servidor).getByText('1 conexión')).toBeInTheDocument()
  })

  it('crea un servidor Oracle con el puerto por defecto', async () => {
    const requests = mockFetch(
      connectionsApi({ 'POST /api/v1/db-servers': () => jsonResponse(server, 201) }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo servidor' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo servidor' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Finanzas')
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Motor' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Oracle' }))
    await userEvent.type(within(dialog).getByLabelText('Host'), 'ora.example.org')
    await userEvent.type(
      within(dialog).getByRole('textbox', { name: /Nombre de servicio/ }),
      'FINPDB',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Guardado')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toEqual({
      name: 'Finanzas',
      description: null,
      engine: 'oracle',
      host: 'ora.example.org',
      port: 1521,
      database: 'FINPDB',
      use_sid: false,
      tls_mode: 'disable',
      ca_cert: null,
    })
  })

  it('crea un servidor Oracle por SID', async () => {
    const requests = mockFetch(
      connectionsApi({ 'POST /api/v1/db-servers': () => jsonResponse(server, 201) }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo servidor' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo servidor' })
    expect(within(dialog).queryByRole('radio', { name: 'SID' })).not.toBeInTheDocument()
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Contabilidad')
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Motor' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Oracle' }))
    await userEvent.type(within(dialog).getByLabelText('Host'), 'ora.example.org')
    await userEvent.click(within(dialog).getByRole('radio', { name: 'SID' }))
    await userEvent.type(within(dialog).getByRole('textbox', { name: /^SID/ }), 'ORCL')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Guardado')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toMatchObject({ engine: 'oracle', database: 'ORCL', use_sid: true })
  })

  it('crea una fuente REST con clave de API y cabeceras', async () => {
    const requests = mockFetch(
      connectionsApi({ 'POST /api/v1/db-servers': () => jsonResponse(server, 201) }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo servidor' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo servidor' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Padrón')
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Motor' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Servicio REST' }))
    expect(within(dialog).queryByLabelText('Host')).not.toBeInTheDocument()
    await userEvent.type(within(dialog).getByLabelText(/URL base/), 'ftp://datos')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await within(dialog).findByText('Debe empezar por http:// o https://')).toBeVisible()

    await userEvent.clear(within(dialog).getByLabelText(/URL base/))
    await userEvent.type(
      within(dialog).getByLabelText(/URL base/),
      'https://datos.example.org/api/',
    )
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Autenticación' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Clave de API' }))
    await userEvent.type(
      within(dialog).getByLabelText(/Cabeceras fijas/),
      'Accept: application/json',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Guardado')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toMatchObject({
      name: 'Padrón',
      engine: 'rest',
      base_url: 'https://datos.example.org/api/',
      tls_mode: 'verify',
      rest: {
        auth: 'api_key',
        api_key_name: 'X-API-Key',
        api_key_in: 'header',
        headers: { Accept: 'application/json' },
        proxy: null,
      },
    })
  })

  it('al editar una credencial sin escribir contraseña no la envía', async () => {
    const requests = mockFetch(
      connectionsApi({
        'PATCH /api/v1/db-credentials/2': () => jsonResponse(credential),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Credenciales' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Lectura' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Editar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Editar credencial' })
    expect(within(dialog).getByText('Déjala vacía para mantener la actual.')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    await waitFor(() => expect(requests.some((r) => r.method === 'PATCH')).toBe(true))
    const patch = requests.find((r) => r.method === 'PATCH')
    expect(await patch?.json()).toEqual({
      name: 'Lectura',
      description: null,
      username: 'lector',
      clear_passphrase: false,
    })
  })

  it('prueba una conexión guardada y muestra el resultado', async () => {
    mockFetch(
      connectionsApi({
        'POST /api/v1/connections/3/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 12,
            server_version: null,
            error: 'password authentication failed',
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Ventas' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Probar conexión' }))

    const alerta = await screen.findByRole('alert')
    expect(alerta).toHaveTextContent('No se puede conectar')
    expect(alerta).toHaveTextContent('password authentication failed')
  })

  it('prueba la combinación del formulario antes de guardar', async () => {
    const requests = mockFetch(
      connectionsApi({
        'POST /api/v1/connections/test': () =>
          jsonResponse({
            ok: true,
            duration_ms: 8,
            server_version: 'PostgreSQL 17.2',
            error: null,
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nueva conexión' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nueva conexión' })
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Servidor' }))
    await userEvent.click(await screen.findByRole('option', { name: /Ventas PG/ }))
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Credencial' }))
    await userEvent.click(await screen.findByRole('option', { name: /Lectura/ }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Probar conexión' }))

    expect(await within(dialog).findByText('PostgreSQL 17.2')).toBeInTheDocument()
    const test = requests.find((r) => r.url.endsWith('/connections/test'))
    expect(await test?.json()).toEqual({ server_id: 1, credential_id: 2, default_schema: null })
  })

  it('muestra los pasos y la pista al probar una conexión', async () => {
    mockFetch(
      connectionsApi({
        'POST /api/v1/connections/3/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 30,
            server_version: null,
            error: 'ORA-01017: invalid username/password',
            hint: 'Revisa el usuario y la contraseña de la credencial.',
            steps: [
              step('dns', 'Resolución DNS', 'ok', 'pg.example.org → 10.0.0.5'),
              step('auth', 'Autenticación', 'failed', 'ORA-01017', 'ORA-01017'),
              step('schema', 'Esquema por defecto', 'skipped', 'No se ha probado.'),
            ],
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Ventas' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Probar conexión' }))

    const alerta = await screen.findByRole('alert')
    expect(alerta).toHaveTextContent('Revisa el usuario y la contraseña de la credencial.')
    const dialog = screen.getByRole('dialog')
    const pasos = within(dialog).getAllByRole('listitem')
    expect(pasos.map((p) => p.dataset.status)).toEqual(['ok', 'failed', 'skipped'])
    expect(pasos[1]).toHaveTextContent('Autenticación')
    expect(pasos[1]).toHaveTextContent('Error')
    expect(pasos[2]).toHaveTextContent('No se ha probado')
  })

  it('prueba un servidor guardado desde la lista', async () => {
    mockFetch(
      connectionsApi({
        'POST /api/v1/db-servers/1/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 15,
            steps: [
              step('dns', 'Resolución DNS', 'ok', 'pg.example.org → 10.0.0.5'),
              step(
                'tcp',
                'Conexión TCP',
                'failed',
                'Conexión rechazada en 10.0.0.5:5432',
                'TCP-rechazada',
                'Comprueba el puerto.',
              ),
            ],
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Ventas PG' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Probar servidor' }))

    const dialog = await screen.findByRole('dialog', { name: 'Probar servidor: Ventas PG' })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'El servidor no responde como se espera',
    )
    const tcp = within(dialog).getAllByRole('listitem')[1]
    expect(tcp).toHaveTextContent('Conexión rechazada en 10.0.0.5:5432')
    expect(tcp).toHaveTextContent('TCP-rechazada')
    expect(tcp).toHaveTextContent('Comprueba el puerto.')
  })

  it('prueba los datos del servidor antes de guardarlo', async () => {
    const requests = mockFetch(
      connectionsApi({
        'POST /api/v1/db-servers/test': () =>
          jsonResponse({
            ok: true,
            duration_ms: 9,
            steps: [
              step('dns', 'Resolución DNS', 'warning', 'localhost es el propio contenedor'),
              step('protocol', 'Servidor Oracle', 'ok', 'Responde como Oracle'),
            ],
          }),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo servidor' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo servidor' })
    const probar = within(dialog).getByRole('button', { name: 'Probar servidor' })
    expect(probar).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Motor' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Oracle' }))
    await userEvent.type(within(dialog).getByLabelText('Host'), 'localhost')
    await userEvent.click(within(dialog).getByRole('radio', { name: 'SID' }))
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'SID' }), 'ORCL')
    await userEvent.click(probar)

    expect(
      await within(dialog).findByText('El servidor responde, con avisos (9 ms)'),
    ).toBeInTheDocument()
    const test = requests.find((r) => r.url.endsWith('/db-servers/test'))
    expect(await test?.json()).toEqual({
      engine: 'oracle',
      host: 'localhost',
      port: 1521,
      database: 'ORCL',
      use_sid: true,
      tls_mode: 'disable',
      ca_cert: null,
    })
  })

  it('edita los límites de una conexión', async () => {
    const requests = mockFetch(
      connectionsApi({ 'PATCH /api/v1/connections/3': () => jsonResponse(connection) }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Ventas' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Editar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Editar conexión' })
    expect(within(dialog).getByLabelText('Tiempo máximo (s)')).toHaveValue('120')
    await userEvent.type(within(dialog).getByLabelText('Consultas simultáneas'), '2')
    await userEvent.clear(within(dialog).getByLabelText('Tiempo máximo (s)'))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    await waitFor(() => expect(requests.some((r) => r.method === 'PATCH')).toBe(true))
    const patch = requests.find((r) => r.method === 'PATCH')
    expect(await patch?.json()).toMatchObject({
      max_concurrency: 2,
      query_timeout_seconds: null,
      max_rows: null,
    })
  })

  it('no permite borrar un servidor en uso', async () => {
    mockFetch(
      connectionsApi({
        'DELETE /api/v1/db-servers/1': () =>
          jsonResponse(
            { error: { code: 'in_use', message: 'El servidor lo usa alguna conexión' } },
            409,
          ),
      }),
    )
    renderApp({ path: '/admin/conexiones' })

    await userEvent.click(await screen.findByRole('tab', { name: 'Servidores' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Ventas PG' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Borrar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Borrar' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Borrar' }))

    expect(await within(dialog).findByText(/lo usa alguna conexión/)).toBeInTheDocument()
  })
})

describe('destinos de los envíos', () => {
  it('lista, prueba y crea un destino', async () => {
    const requests = mockFetch(
      connectionsApi({
        'GET /api/v1/delivery-targets': () =>
          jsonResponse([
            {
              id: 5,
              name: 'NAS Urbanismo',
              description: null,
              kind: 'smb',
              address: '\\\\nas\\urbanismo',
              credential: { id: 2, name: 'Lectura', username: 'lector' },
              options: { port: 445, encrypt: false },
              is_active: true,
              delivery_count: 2,
              updated_at: '2026-12-01T10:00:00Z',
            },
          ]),
        'POST /api/v1/delivery-targets/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 12,
            steps: [
              step('dns', 'DNS', 'ok', 'nas → 10.0.0.5'),
              step('tcp', 'Conexión TCP', 'ok', 'Puerto 445 abierto'),
              step(
                'session',
                'Inicio de sesión',
                'failed',
                'El servidor no acepta el usuario o la contraseña.',
                'SMB-auth',
              ),
              step('write', 'Escritura en la carpeta', 'skipped', ''),
            ],
          }),
        'POST /api/v1/delivery-targets': () => jsonResponse({}, 201),
      }),
    )
    renderApp({ path: '/admin/conexiones' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Destinos' }))
    expect(await screen.findByText('NAS Urbanismo')).toBeInTheDocument()
    expect(screen.getByText('\\\\nas\\urbanismo')).toBeInTheDocument()
    expect(screen.getByText('2 envíos')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Nuevo destino' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nuevo destino' }))
    await userEvent.type(dialog.getByRole('textbox', { name: 'Nombre' }), 'NAS Conta')
    await userEvent.type(dialog.getByRole('textbox', { name: /^Dirección/ }), 'nas/conta')
    await userEvent.click(dialog.getByRole('button', { name: 'Probar destino' }))
    expect(await dialog.findByText(/Debe ser/)).toBeInTheDocument()

    const address = dialog.getByRole('textbox', { name: /^Dirección/ })
    await userEvent.clear(address)
    await userEvent.type(address, '\\\\nas\\conta')
    await userEvent.click(dialog.getByRole('combobox', { name: /^Credencial/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Lectura (lector)' }))
    await userEvent.click(dialog.getByRole('button', { name: 'Probar destino' }))
    expect(await dialog.findByText('No se puede entregar en el destino')).toBeInTheDocument()
    expect(dialog.getByText('SMB-auth')).toBeInTheDocument()

    await userEvent.click(dialog.getByRole('button', { name: 'Guardar' }))
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/delivery-targets'))).toBe(
        true,
      ),
    )
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/delivery-targets'))!
    expect(await post.json()).toMatchObject({
      name: 'NAS Conta',
      kind: 'smb',
      address: '\\\\nas\\conta',
      credential_id: 2,
      options: { port: 445, encrypt: false },
      is_active: true,
    })
  })
})

// Partida para que los detectores de claves no la tomen por una clave de verdad.
const CABECERA_CLAVE = `-----BEGIN OPENSSH ${'PRIVATE'} KEY-----`

describe('credenciales con clave SSH y destinos SFTP', () => {
  it('crea una credencial con clave SSH', async () => {
    const requests = mockFetch(
      connectionsApi({ 'POST /api/v1/db-credentials': () => jsonResponse({}, 201) }),
    )
    renderApp({ path: '/admin/conexiones' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Credenciales' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nueva credencial' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nueva credencial' }))
    await userEvent.type(dialog.getByRole('textbox', { name: 'Nombre' }), 'SFTP Contabilidad')
    await userEvent.click(dialog.getByRole('radio', { name: 'Clave SSH' }))
    await userEvent.type(dialog.getByRole('textbox', { name: 'Usuario' }), 'envios')
    expect(dialog.getByLabelText(/^Frase de paso/)).toBeInTheDocument()
    await userEvent.type(dialog.getByRole('textbox', { name: /^Clave privada/ }), CABECERA_CLAVE)
    await userEvent.click(dialog.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(requests.some((r) => r.method === 'POST')).toBe(true))
    const post = requests.find((r) => r.method === 'POST')!
    expect(await post.json()).toEqual({
      name: 'SFTP Contabilidad',
      description: null,
      kind: 'ssh_key',
      username: 'envios',
      private_key: CABECERA_CLAVE,
    })
  })

  it('prueba un destino SFTP y acepta la huella del servidor', async () => {
    const huella = 'SHA256:i3q8IHvJzudpheyqtx9ViO0xvyLM1pbdT++q8HrWalI'
    const requests = mockFetch(
      connectionsApi({
        'GET /api/v1/db-credentials': () =>
          jsonResponse([
            credential,
            { ...credential, id: 4, name: 'Clave SFTP', kind: 'ssh_key', username: 'envios' },
          ]),
        'POST /api/v1/delivery-targets/test': () =>
          jsonResponse({
            ok: true,
            duration_ms: 40,
            steps: [
              step('dns', 'DNS', 'ok', 'sftp → 10.0.0.9'),
              step('tcp', 'Conexión TCP', 'ok', 'Puerto 22 abierto'),
              {
                ...step('host_key', 'Huella del servidor', 'warning', `Huella: ${huella}.`),
                detail: { fingerprint: huella, key_type: 'ssh-ed25519' },
              },
              step('session', 'Inicio de sesión', 'ok', 'Sesión SFTP iniciada'),
              step('write', 'Escritura en la carpeta', 'ok', 'Fichero de prueba escrito'),
            ],
          }),
        'POST /api/v1/delivery-targets': () => jsonResponse({}, 201),
      }),
    )
    renderApp({ path: '/admin/conexiones' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Destinos' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo destino' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nuevo destino' }))
    await userEvent.type(dialog.getByRole('textbox', { name: 'Nombre' }), 'SFTP Conta')
    await userEvent.click(dialog.getByRole('combobox', { name: /^Tipo/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'SFTP' }))
    await userEvent.type(
      dialog.getByRole('textbox', { name: /^Dirección/ }),
      'sftp://sftp.empresa.es/entrada',
    )
    await userEvent.click(dialog.getByRole('combobox', { name: /^Credencial/ }))
    expect(await screen.findByRole('option', { name: /Clave SFTP/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('option', { name: /Clave SFTP/ }))
    await userEvent.click(dialog.getByRole('button', { name: 'Probar destino' }))
    await userEvent.click(
      await dialog.findByRole('button', { name: `Aceptar la huella ${huella}` }),
    )
    expect(dialog.getByRole('textbox', { name: /^Huella del servidor/ })).toHaveValue(huella)
    expect(dialog.getByText(/Huella aceptada/)).toBeInTheDocument()

    await userEvent.click(dialog.getByRole('button', { name: 'Guardar' }))
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'POST' && r.url.endsWith('/delivery-targets'))).toBe(
        true,
      ),
    )
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/delivery-targets'))!
    expect(await post.json()).toMatchObject({
      kind: 'sftp',
      address: 'sftp://sftp.empresa.es/entrada',
      credential_id: 4,
      options: { host_key: huella },
    })
  })

  it('no ofrece claves SSH en una carpeta de red', async () => {
    mockFetch(
      connectionsApi({
        'GET /api/v1/db-credentials': () =>
          jsonResponse([credential, { ...credential, id: 4, name: 'Clave SFTP', kind: 'ssh_key' }]),
      }),
    )
    renderApp({ path: '/admin/conexiones' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Destinos' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo destino' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nuevo destino' }))
    await userEvent.click(dialog.getByRole('combobox', { name: /^Credencial/ }))
    expect(await screen.findByRole('option', { name: 'Lectura (lector)' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Clave SFTP/ })).not.toBeInTheDocument()
  })
})

describe('destinos REST', () => {
  it('crea un destino REST sin credencial y pide la URL del token con OAuth2', async () => {
    const requests = mockFetch(
      connectionsApi({ 'POST /api/v1/delivery-targets': () => jsonResponse({}, 201) }),
    )
    renderApp({ path: '/admin/conexiones' })
    await userEvent.click(await screen.findByRole('tab', { name: 'Destinos' }))
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo destino' }))
    const dialog = within(await screen.findByRole('dialog', { name: 'Nuevo destino' }))
    await userEvent.type(dialog.getByRole('textbox', { name: 'Nombre' }), 'API Conta')
    await userEvent.click(dialog.getByRole('combobox', { name: /^Tipo/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Servicio REST' }))
    await userEvent.type(
      dialog.getByRole('textbox', { name: /^Dirección/ }),
      'https://conta.empresa.es/api/ficheros',
    )
    await userEvent.click(dialog.getByRole('combobox', { name: /^Autenticación/ }))
    await userEvent.click(await screen.findByRole('option', { name: /^OAuth2/ }))
    await userEvent.click(dialog.getByRole('button', { name: 'Guardar' }))
    expect(dialog.getAllByText('Obligatorio').length).toBeGreaterThan(0)

    await userEvent.click(dialog.getByRole('combobox', { name: /^Autenticación/ }))
    await userEvent.click(await screen.findByRole('option', { name: 'Ninguna' }))
    await userEvent.type(dialog.getByRole('textbox', { name: /^Cabeceras fijas/ }), 'X-Origen: cm')
    await userEvent.type(dialog.getByRole('textbox', { name: /^Ruta de prueba/ }), '/salud')
    await userEvent.click(dialog.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(requests.some((r) => r.method === 'POST')).toBe(true))
    const body = await requests.find((r) => r.method === 'POST')!.json()
    expect(body).toMatchObject({
      kind: 'rest',
      address: 'https://conta.empresa.es/api/ficheros',
      credential_id: null,
      options: {
        method: 'POST',
        body: 'multipart',
        auth: 'none',
        headers: { 'X-Origen': 'cm' },
        test_path: '/salud',
        tls_verify: true,
      },
    })
  })
})
