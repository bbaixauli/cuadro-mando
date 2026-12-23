import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { LdapTestResult } from '../../api/ldap'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'jefa', is_superuser: true })

function api(result: LdapTestResult, ldapEnabled = true) {
  return {
    ...sessionHandlers(admin),
    '/api/v1/info': () =>
      jsonResponse({
        name: 'cuadro-mando',
        version: '1',
        environment: 'test',
        ldap_enabled: ldapEnabled,
      }),
    'GET /api/v1/users': () => jsonResponse({ items: [], total: 0, offset: 0, limit: 25 }),
    'GET /api/v1/roles': () => jsonResponse([]),
    'POST /api/v1/ldap/test': () => jsonResponse(result),
  }
}

const step = (key: string, title: string, status: 'ok' | 'warning' | 'failed' | 'skipped') => ({
  key,
  title,
  status,
  message: `${title}: ${status}`,
  hint: status === 'failed' ? 'Revisa CM_LDAP__USER_SEARCH_FILTER.' : null,
  code: status === 'failed' ? 'LDAP-usuario' : null,
  duration_ms: 2,
  detail: {},
})

describe('probar LDAP', () => {
  it('no aparece sin LDAP', async () => {
    mockFetch(api({ ok: true, duration_ms: 1, steps: [], user: null }, false))
    renderApp({ path: '/admin/usuarios' })

    expect(await screen.findByRole('button', { name: 'Nuevo usuario' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Probar LDAP' })).not.toBeInTheDocument()
  })

  it('prueba un usuario y muestra sus grupos y roles', async () => {
    const requests = mockFetch(
      api({
        ok: true,
        duration_ms: 40,
        steps: [step('config', 'Configuración', 'ok'), step('password', 'Contraseña', 'ok')],
        user: {
          dn: 'uid=ana,ou=usuarios,dc=example,dc=org',
          display_name: 'Ana García',
          email: 'ana@example.org',
          attributes: { departmentNumber: ['VENTAS'] },
          groups: ['comerciales', 'direccion'],
          roles: ['Dirección'],
          exists: false,
        },
      }),
    )
    renderApp({ path: '/admin/usuarios' })

    await userEvent.click(await screen.findByRole('button', { name: 'Probar LDAP' }))
    const dialog = await screen.findByRole('dialog', { name: 'Probar LDAP' })
    const password = within(dialog).getByLabelText('Contraseña')
    expect(password).toBeDisabled()
    await userEvent.type(within(dialog).getByLabelText('Usuario'), 'ana')
    await userEvent.type(password, 'secreta')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Probar' }))

    expect(await within(dialog).findByText('LDAP funciona (40 ms)')).toBeVisible()
    const usuario = within(dialog).getByRole('table', { name: 'Usuario en el directorio' })
    expect(usuario).toHaveTextContent('uid=ana,ou=usuarios,dc=example,dc=org')
    expect(usuario).toHaveTextContent('VENTAS')
    expect(usuario).toHaveTextContent('direccion')
    expect(usuario).toHaveTextContent('Dirección')
    expect(usuario).toHaveTextContent('Se creará en su primer acceso')
    const test = requests.find((r) => r.url.endsWith('/ldap/test'))
    expect(await test?.json()).toEqual({ username: 'ana', password: 'secreta' })
  })

  it('muestra el paso que falla con su pista, también desde roles', async () => {
    mockFetch(
      api({
        ok: false,
        duration_ms: 12,
        steps: [
          step('config', 'Configuración', 'ok'),
          step('user', 'Usuario', 'failed'),
          step('groups', 'Grupos', 'skipped'),
        ],
        user: null,
      }),
    )
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Probar LDAP' }))
    const dialog = await screen.findByRole('dialog', { name: 'Probar LDAP' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Probar' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Usuario: failed')
    const pasos = within(dialog).getAllByRole('listitem')
    expect(pasos.map((p) => p.dataset.status)).toEqual(['ok', 'failed', 'skipped'])
    expect(pasos[1]).toHaveTextContent('Revisa CM_LDAP__USER_SEARCH_FILTER.')
    expect(pasos[1]).toHaveTextContent('LDAP-usuario')
  })
})
