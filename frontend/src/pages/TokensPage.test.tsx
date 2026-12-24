import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Token } from '../api/tokens'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../test/render'

function token(overrides: Partial<Token> = {}): Token {
  return {
    id: 1,
    name: 'Informe semanal',
    prefix: 'cm_ab12cd34',
    scopes: ['read'],
    status: 'active',
    created_at: '2026-01-01T00:00:00Z',
    expires_at: '2026-04-01T00:00:00Z',
    revoked_at: null,
    last_used_at: null,
    last_used_ip: null,
    ...overrides,
  }
}

describe('tokens de API', () => {
  it('lista mis tokens con su estado', async () => {
    mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tokens': () =>
        jsonResponse([
          token({ last_used_ip: '10.0.0.5', last_used_at: '2026-02-01T10:00:00Z' }),
          token({ id: 2, name: 'Antiguo', status: 'revoked', scopes: ['upload'] }),
        ]),
    })
    renderApp({ path: '/tokens' })

    const fila = (await screen.findByText('Informe semanal')).closest('tr')!
    expect(within(fila).getByText('Activo')).toBeInTheDocument()
    expect(within(fila).getByText('10.0.0.5')).toBeInTheDocument()
    const revocado = screen.getByText('Antiguo').closest('tr')!
    expect(within(revocado).getByText('Revocado')).toBeInTheDocument()
    expect(within(revocado).queryByRole('button')).not.toBeInTheDocument()
  })

  it('crea un token y lo muestra una sola vez', async () => {
    const tokens: Token[] = []
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tokens': () => jsonResponse(tokens),
      'POST /api/v1/tokens': () => {
        tokens.push(token({ scopes: ['read', 'upload'] }))
        return jsonResponse({ ...tokens[0], token: 'cm_ab12cd34_SECRETO' }, 201)
      },
    })
    renderApp({ path: '/tokens' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo token' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo token' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Informe semanal')
    await userEvent.click(within(dialog).getByLabelText('Carga'))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    const creado = await screen.findByRole('dialog', { name: 'Token creado' })
    expect(within(creado).getByText('cm_ab12cd34_SECRETO')).toBeInTheDocument()
    expect(creado).toHaveTextContent('no se volverá a mostrar')
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toEqual({
      name: 'Informe semanal',
      scopes: ['read', 'upload'],
      expires_in_days: 90,
    })

    await userEvent.click(within(creado).getByRole('button', { name: 'Hecho' }))
    await waitFor(() => expect(screen.queryByText('cm_ab12cd34_SECRETO')).not.toBeInTheDocument())
    expect(await screen.findByText('Informe semanal')).toBeInTheDocument()
  })

  it('exige al menos un ámbito', async () => {
    mockFetch({ ...sessionHandlers(), 'GET /api/v1/tokens': () => jsonResponse([]) })
    renderApp({ path: '/tokens' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo token' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo token' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'x')
    await userEvent.click(within(dialog).getByLabelText('Lectura'))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await within(dialog).findByText('Elige al menos un ámbito')).toBeInTheDocument()
  })

  it('revoca un token', async () => {
    let lista = [token()]
    const requests = mockFetch({
      ...sessionHandlers(),
      'GET /api/v1/tokens': () => jsonResponse(lista),
      'DELETE /api/v1/tokens/1': () => {
        lista = [token({ status: 'revoked' })]
        return new Response(null, { status: 204 })
      },
    })
    renderApp({ path: '/tokens' })

    await userEvent.click(
      await screen.findByRole('button', { name: 'Revocar el token Informe semanal' }),
    )

    expect(await screen.findByText('Revocado')).toBeInTheDocument()
    expect(requests.some((r) => r.method === 'DELETE')).toBe(true)
  })

  it('el menú de usuario lleva a los tokens y oculta el cambio de contraseña a LDAP', async () => {
    mockFetch({
      ...sessionHandlers(makeUser({ auth_source: 'ldap' })),
      'GET /api/v1/tokens': () => jsonResponse([]),
    })
    const { router } = renderApp()

    await userEvent.click(await screen.findByRole('button', { name: /^Menú de usuario/ }))
    expect(screen.queryByRole('menuitem', { name: 'Cambiar contraseña' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('menuitem', { name: 'Tokens de API' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/tokens'))
  })
})
