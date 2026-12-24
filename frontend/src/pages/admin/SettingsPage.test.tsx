import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Setting, SettingsGroup } from '../../api/settings'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'sistemas' })

const field = (name: string, overrides: Partial<Setting> = {}): Setting => ({
  name,
  env_var: `CM_X__${name.toUpperCase()}`,
  description: `Ayuda de ${name}.`,
  value: 5,
  default: 5,
  secret: false,
  is_set: null,
  source: 'default',
  env_ignored: false,
  spec: { kind: 'integer', nullable: false, multiline: false, minimum: 1 },
  ...overrides,
})

const auth: SettingsGroup = {
  group: 'auth',
  title: 'Autenticación y sesiones',
  stored: true,
  fields: [
    field('max_failed_logins', {
      env_var: 'CM_AUTH__MAX_FAILED_LOGINS',
      value: 3,
      source: 'admin',
      env_ignored: true,
    }),
    field('lockout_minutes', { env_var: 'CM_AUTH__LOCKOUT_MINUTES', value: 15, default: 15 }),
  ],
}

const ldap: SettingsGroup = {
  group: 'ldap',
  title: 'LDAP / Active Directory',
  stored: true,
  fields: [
    field('enabled', {
      value: true,
      default: false,
      source: 'admin',
      spec: { kind: 'boolean', nullable: false, multiline: false },
    }),
    field('required_group', {
      value: null,
      default: null,
      spec: { kind: 'string', nullable: true, multiline: false },
    }),
  ],
}

const llm: SettingsGroup = {
  group: 'llm',
  title: 'LLM',
  stored: false,
  fields: [
    field('base_url', {
      value: 'http://llm',
      default: null,
      source: 'env',
      spec: { kind: 'string', nullable: true, multiline: false },
    }),
    field('api_key', {
      value: null,
      default: null,
      secret: true,
      is_set: true,
      source: 'env',
      spec: { kind: 'secret', nullable: true, multiline: false },
    }),
    field('model', {
      value: 'general',
      default: null,
      source: 'env',
      spec: { kind: 'string', nullable: true, multiline: false },
    }),
  ],
}

const mail: SettingsGroup = {
  group: 'mail',
  title: 'Correo',
  stored: true,
  fields: [
    field('host', {
      value: 'smtp.empresa.es',
      default: null,
      source: 'admin',
      spec: { kind: 'string', nullable: true, multiline: false },
    }),
  ],
}

function api(extra: Record<string, (request: Request) => Response | Promise<Response>> = {}) {
  return {
    ...sessionHandlers(admin, ['settings.manage']),
    'GET /api/v1/settings': () => jsonResponse([auth, ldap, llm, mail]),
    ...extra,
  }
}

const saved = (group: SettingsGroup) => () => jsonResponse(group)

describe('configuración', () => {
  it('muestra el origen de cada valor y guarda solo lo cambiado', async () => {
    const requests = mockFetch(api({ 'PUT /api/v1/settings/auth': saved(auth) }))
    renderApp({ path: '/admin/configuracion' })

    expect(await screen.findByRole('heading', { name: 'Configuración' })).toBeVisible()
    expect(screen.getByRole('tab', { name: 'Autenticación y sesiones' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByText('Administración')).toBeVisible()
    expect(
      screen.getByText(/CM_AUTH__MAX_FAILED_LOGINS sigue en el entorno con otro valor/),
    ).toBeVisible()
    const save = screen.getByRole('button', { name: 'Guardar' })
    expect(save).toBeDisabled()

    const minutes = screen.getByLabelText('Bloqueo (minutos)')
    await userEvent.clear(minutes)
    await userEvent.type(minutes, '30')
    await userEvent.click(
      screen.getByRole('button', {
        name: 'Volver al valor por defecto: Intentos fallidos antes de bloquear',
      }),
    )
    expect(screen.getByText('Volverá al valor por defecto al guardar.')).toBeVisible()
    await userEvent.click(save)

    expect(await screen.findByText('Configuración guardada.')).toBeVisible()
    const put = requests.find((r) => r.method === 'PUT')
    expect(await put?.json()).toEqual({
      force: false,
      values: { lockout_minutes: 30 },
      reset: ['max_failed_logins'],
    })
  })

  it('marca los campos que no son válidos', async () => {
    mockFetch(
      api({
        'PUT /api/v1/settings/auth': () =>
          jsonResponse(
            {
              error: {
                code: 'invalid_settings',
                message: 'Algunos valores no son válidos',
                detail: [{ field: 'lockout_minutes', message: 'Debe ser mayor que 0' }],
              },
            },
            422,
          ),
      }),
    )
    renderApp({ path: '/admin/configuracion' })

    const minutes = await screen.findByLabelText('Bloqueo (minutos)')
    await userEvent.clear(minutes)
    await userEvent.type(minutes, '9')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Debe ser mayor que 0')).toBeVisible()
    expect(minutes).toHaveAttribute('aria-invalid', 'true')
  })

  it('avisa antes de guardar un LDAP con el que no se podría entrar', async () => {
    let calls = 0
    const requests = mockFetch(
      api({
        'PUT /api/v1/settings/ldap': () => {
          calls += 1
          return calls === 1
            ? jsonResponse(
                {
                  error: {
                    code: 'would_lock_out',
                    message: 'No perteneces al grupo requerido «admins».',
                    detail: { reason: 'required_group' },
                  },
                },
                422,
              )
            : jsonResponse(ldap)
        },
      }),
    )
    renderApp({ path: '/admin/configuracion?grupo=ldap' })

    await userEvent.type(await screen.findByLabelText('Grupo requerido'), 'admins')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    const dialog = await screen.findByRole('dialog', { name: 'Podrías quedarte sin poder entrar' })
    expect(dialog).toHaveTextContent('No perteneces al grupo requerido «admins».')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar de todas formas' }))

    expect(await screen.findByText('Configuración guardada.')).toBeVisible()
    const puts = requests.filter((r) => r.method === 'PUT')
    expect(await puts[1]?.json()).toMatchObject({
      force: true,
      values: { required_group: 'admins' },
    })
  })

  it('prueba LDAP con los valores del formulario', async () => {
    const requests = mockFetch(
      api({
        'POST /api/v1/settings/ldap/test': () =>
          jsonResponse({ ok: true, duration_ms: 12, steps: [], user: null }),
      }),
    )
    renderApp({ path: '/admin/configuracion?grupo=ldap' })

    await userEvent.type(await screen.findByLabelText('Grupo requerido'), 'admins')
    await userEvent.click(screen.getByRole('button', { name: 'Probar con estos valores' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Probar' }))

    expect(await within(dialog).findByText('LDAP funciona (12 ms)')).toBeVisible()
    const test = requests.find((r) => r.url.endsWith('/settings/ldap/test'))
    expect(await test?.json()).toEqual({
      values: { required_group: 'admins' },
      reset: [],
      username: null,
      password: null,
    })
  })

  it('prueba el correo y envía un correo de prueba', async () => {
    const requests = mockFetch(
      api({
        'POST /api/v1/settings/mail/test': () =>
          jsonResponse({
            ok: false,
            duration_ms: 40,
            steps: [
              {
                key: 'session',
                title: 'Inicio de sesión SMTP',
                status: 'failed',
                message: 'El servidor no acepta el usuario o la contraseña',
                hint: 'Revisa el usuario y la contraseña.',
                code: 'CORREO-auth',
                duration_ms: 40,
                detail: {},
              },
            ],
          }),
      }),
    )
    renderApp({ path: '/admin/configuracion?grupo=mail' })

    expect(await screen.findByText('Servidor SMTP')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Probar con estos valores' }))
    const dialog = within(await screen.findByRole('dialog'))
    await userEvent.type(
      dialog.getByRole('textbox', { name: /Enviar un correo de prueba a/ }),
      'ana@empresa.es',
    )
    await userEvent.click(dialog.getByRole('button', { name: 'Probar' }))

    expect(await dialog.findByText('El servidor de correo no funciona')).toBeVisible()
    expect(
      dialog.getAllByText('El servidor no acepta el usuario o la contraseña'),
    ).not.toHaveLength(0)
    const test = requests.find((r) => r.url.endsWith('/settings/mail/test'))
    expect(await test?.json()).toEqual({ values: {}, reset: [], to: 'ana@empresa.es' })
  })

  it('la clave del LLM es de solo escritura y los modelos salen del servidor', async () => {
    const requests = mockFetch(
      api({
        'POST /api/v1/settings/llm/models': () =>
          jsonResponse({
            models: [
              { id: 'general', max_input_tokens: 128000, max_output_tokens: 8192 },
              { id: 'grande', max_input_tokens: null, max_output_tokens: null },
            ],
            error: null,
            hint: null,
          }),
        'PUT /api/v1/settings/llm': saved(llm),
      }),
    )
    renderApp({ path: '/admin/configuracion?grupo=llm' })

    expect(await screen.findByText(/Este grupo aún sale del entorno/)).toBeVisible()
    const key = screen.getByLabelText('Clave')
    expect(key).toHaveValue('')
    expect(key).toHaveAttribute('placeholder', 'Configurada (escribe otra para cambiarla)')
    await userEvent.type(key, 'sk-nueva')

    await userEvent.click(screen.getByRole('button', { name: 'Cargar modelos del servidor' }))
    expect(await screen.findByText(/2 modelos del servidor/)).toBeVisible()
    const models = requests.find((r) => r.url.endsWith('/llm/models'))
    expect(await models?.json()).toEqual({ values: { api_key: 'sk-nueva' }, reset: [] })
    const model = screen.getByRole('combobox', { name: 'Modelo por defecto' })
    await userEvent.clear(model)
    await userEvent.click(model)
    expect(await screen.findByText(/^entrada 128.000 · salida/)).toBeInTheDocument()
    await userEvent.click(screen.getByText('grande'))

    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(requests.some((r) => r.method === 'PUT')).toBe(true))
    const put = requests.find((r) => r.method === 'PUT')
    expect(await put?.json()).toEqual({
      force: false,
      values: { api_key: 'sk-nueva', model: 'grande' },
      reset: [],
    })
  })

  it('el menú solo la muestra con el permiso', async () => {
    mockFetch(api())
    renderApp({ path: '/admin/configuracion' })

    expect(await screen.findByRole('link', { name: 'Configuración' })).toHaveAttribute(
      'href',
      '/admin/configuracion',
    )
  })
})
