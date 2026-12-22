import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { User } from '../../api/auth'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'jefa', display_name: 'Jefa', is_superuser: true })

function usersApi(initial: User[]) {
  const users = [...initial]
  return {
    users,
    handlers: {
      ...sessionHandlers(admin),
      'GET /api/v1/users': (req: Request) => {
        const q = new URL(req.url).searchParams.get('q')?.toLowerCase() ?? ''
        const items = users.filter(
          (u) => u.username.includes(q) || u.display_name.toLowerCase().includes(q),
        )
        return jsonResponse({ items, total: items.length, offset: 0, limit: 25 })
      },
      'POST /api/v1/users': async (req: Request) => {
        const body = (await req.json()) as { username: string; display_name: string }
        if (users.some((u) => u.username === body.username)) {
          return jsonResponse(
            { error: { code: 'username_taken', message: 'Ya existe un usuario con ese nombre' } },
            409,
          )
        }
        const user = makeUser({ id: users.length + 10, ...body, must_change_password: true })
        users.push(user)
        return jsonResponse(user, 201)
      },
    },
  }
}

describe('administración de usuarios', () => {
  it('lista los usuarios con su estado', async () => {
    const { handlers } = usersApi([
      admin,
      makeUser({ id: 2, username: 'luis', display_name: 'Luis', locked: true }),
    ])
    mockFetch(handlers)
    renderApp({ path: '/admin/usuarios' })

    const row = (await screen.findByText('luis')).closest('tr')!
    expect(within(row).getByText('Bloqueado')).toBeInTheDocument()
    expect(
      within(screen.getByText('jefa').closest('tr')!).getByText('Superusuario'),
    ).toBeInTheDocument()
  })

  it('busca usuarios', async () => {
    const { handlers } = usersApi([
      admin,
      makeUser({ id: 2, username: 'luis', display_name: 'Luis' }),
    ])
    mockFetch(handlers)
    renderApp({ path: '/admin/usuarios' })
    await screen.findByText('luis')

    await userEvent.type(screen.getByLabelText('Buscar por usuario o nombre'), 'lu')

    await waitFor(() => expect(screen.queryByText('jefa')).not.toBeInTheDocument())
    expect(screen.getByText('luis')).toBeInTheDocument()
  })

  it('crea un usuario enviando la cabecera CSRF', async () => {
    document.cookie = 'cm_csrf=csrf-cookie'
    const { handlers } = usersApi([admin])
    const requests = mockFetch(handlers)
    renderApp({ path: '/admin/usuarios' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo usuario' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Usuario'), 'marta')
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Marta Ruiz')
    await userEvent.type(within(dialog).getByLabelText('Contraseña inicial'), 'Inicial-Marta-2026')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Usuario creado')).toBeInTheDocument()
    expect(await screen.findByText('marta')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST' && r.url.endsWith('/api/v1/users'))
    expect(post?.headers.get('X-CSRF-Token')).toBe('csrf-cookie')
    expect(await post?.json()).toMatchObject({
      username: 'marta',
      must_change_password: true,
      email: null,
    })
  })

  it('muestra el error si el usuario ya existe', async () => {
    const { handlers } = usersApi([admin])
    mockFetch(handlers)
    renderApp({ path: '/admin/usuarios' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo usuario' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Usuario'), 'jefa')
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Otra')
    await userEvent.type(within(dialog).getByLabelText('Contraseña inicial'), 'Inicial-Otra-2026')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Ya existe un usuario con ese nombre',
    )
  })

  it('un usuario sin permisos no accede', async () => {
    mockFetch(sessionHandlers(makeUser()))
    const { router } = renderApp({ path: '/admin/usuarios' })

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })
})
