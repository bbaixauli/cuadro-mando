import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Permission, User } from '../../api/auth'
import { jsonResponse, makeUser, mockFetch, renderApp, sessionHandlers } from '../../test/render'

const admin = makeUser({ id: 1, username: 'jefa', display_name: 'Jefa', is_superuser: true })

const roles = [
  { id: 1, name: 'Analistas', description: null, permissions: [], ldap_groups: [], user_count: 0 },
  { id: 2, name: 'Auditores', description: null, permissions: [], ldap_groups: [], user_count: 0 },
]

function usersApi(initial: User[], me: User = admin, permissions: Permission[] = []) {
  const users = [...initial]
  return {
    users,
    handlers: {
      ...sessionHandlers(me, permissions),
      'GET /api/v1/roles': () => jsonResponse(roles),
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

  it('muestra y asigna roles', async () => {
    const luis = makeUser({
      id: 2,
      username: 'luis',
      display_name: 'Luis',
      roles: [{ id: 1, name: 'Analistas' }],
    })
    const { handlers } = usersApi([admin, luis])
    const requests = mockFetch({
      ...handlers,
      'PATCH /api/v1/users/2': () => jsonResponse({ ...luis, roles }),
    })
    renderApp({ path: '/admin/usuarios' })

    const fila = (await screen.findByText('luis')).closest('tr')!
    expect(within(fila).getByText('Analistas')).toBeInTheDocument()
    expect(within(screen.getByText('jefa').closest('tr')!).getByText('Sin roles')).toBeVisible()

    await userEvent.click(within(fila).getByRole('button', { name: 'Acciones: luis' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Editar usuario' }))
    const dialog = await screen.findByRole('dialog', { name: 'Editar usuario' })
    await userEvent.click(within(dialog).getByRole('combobox', { name: 'Roles' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Auditores' }))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Usuario actualizado')).toBeInTheDocument()
    const patch = requests.find((r) => r.method === 'PATCH')
    expect(await patch?.json()).toMatchObject({ role_ids: [1, 2], is_superuser: false })
  })

  it('quien no es superusuario no gestiona superusuarios', async () => {
    const gestora = makeUser({ id: 3, username: 'eva', display_name: 'Eva' })
    const { handlers } = usersApi([admin, gestora], gestora, ['users.manage'])
    const requests = mockFetch({
      ...handlers,
      'PATCH /api/v1/users/3': () => jsonResponse(gestora),
    })
    renderApp({ path: '/admin/usuarios' })

    const filaJefa = (await screen.findByText('jefa')).closest('tr')!
    expect(within(filaJefa).queryByRole('button')).not.toBeInTheDocument()

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo usuario' }))
    const crear = await screen.findByRole('dialog', { name: 'Nuevo usuario' })
    expect(within(crear).queryByLabelText('Superusuario')).not.toBeInTheDocument()
    await userEvent.click(within(crear).getByRole('button', { name: 'Cancelar' }))

    await userEvent.click(screen.getByRole('button', { name: 'Acciones: eva' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Editar usuario' }))
    const editar = await screen.findByRole('dialog', { name: 'Editar usuario' })
    await userEvent.click(within(editar).getByRole('button', { name: 'Guardar' }))

    await waitFor(() => expect(requests.some((r) => r.method === 'PATCH')).toBe(true))
    const patch = requests.find((r) => r.method === 'PATCH')
    expect(await patch?.json()).not.toHaveProperty('is_superuser')
  })

  it('los datos de un usuario LDAP no se editan y se ven sus atributos', async () => {
    const ana = makeUser({
      id: 2,
      username: 'ana',
      auth_source: 'ldap',
      attributes: { departmentNumber: ['VENTAS'] },
      synced_at: '2026-12-01T10:00:00Z',
    })
    const { handlers } = usersApi([admin, ana])
    const requests = mockFetch({ ...handlers, 'PATCH /api/v1/users/2': () => jsonResponse(ana) })
    renderApp({ path: '/admin/usuarios' })

    const fila = (await screen.findByText('ana')).closest('tr')!
    expect(within(fila).getByText('LDAP')).toBeInTheDocument()
    await userEvent.click(within(fila).getByRole('button', { name: 'Acciones: ana' }))
    expect(
      screen.queryByRole('menuitem', { name: 'Establecer contraseña' }),
    ).not.toBeInTheDocument()
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Editar usuario' }))
    const dialog = await screen.findByRole('dialog', { name: 'Editar usuario' })

    expect(within(dialog).getByLabelText('Nombre')).toBeDisabled()
    expect(within(dialog).getByText('VENTAS')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(requests.some((r) => r.method === 'PATCH')).toBe(true))
    const body = (await requests.find((r) => r.method === 'PATCH')?.json()) as object
    expect(body).not.toHaveProperty('display_name')
    expect(body).not.toHaveProperty('email')
  })

  it('crea una cuenta de servicio y gestiona sus tokens', async () => {
    const robot = makeUser({ id: 9, username: 'etl', display_name: 'ETL', auth_source: 'service' })
    const { handlers } = usersApi([admin, robot])
    const requests = mockFetch({
      ...handlers,
      'POST /api/v1/users/service-accounts': () => jsonResponse(robot, 201),
      'GET /api/v1/users/9/tokens': () => jsonResponse([]),
    })
    renderApp({ path: '/admin/usuarios' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nueva cuenta de servicio' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nueva cuenta de servicio' })
    await userEvent.type(within(dialog).getByLabelText('Usuario'), 'etl')
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'ETL')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByText('Cuenta de servicio creada')).toBeInTheDocument()
    const post = requests.find((r) => r.url.endsWith('/service-accounts'))
    expect(await post?.json()).toEqual({
      username: 'etl',
      display_name: 'ETL',
      email: null,
      role_ids: [],
    })

    const fila = screen.getByText('etl').closest('tr')!
    expect(within(fila).getByText('Cuenta de servicio')).toBeInTheDocument()
    await userEvent.click(within(fila).getByRole('button', { name: 'Acciones: etl' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Tokens de API' }))
    const tokens = await screen.findByRole('dialog', { name: 'Tokens de API: etl' })
    expect(await within(tokens).findByText('No hay tokens.')).toBeInTheDocument()
  })

  it('un usuario sin permisos no accede', async () => {
    mockFetch(sessionHandlers(makeUser()))
    const { router } = renderApp({ path: '/admin/usuarios' })

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })

  it('permite ver la aplicación como otro usuario, en solo lectura, y salir', async () => {
    const luis = makeUser({ id: 2, username: 'luis', display_name: 'Luis' })
    const { handlers } = usersApi([admin, luis])
    const requests = mockFetch({
      ...handlers,
      'POST /api/v1/auth/view-as': () => jsonResponse({ user: luis, permissions: [] }),
    })
    const { router } = renderApp({ path: '/admin/usuarios' })

    // No se ofrece verse a uno mismo.
    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: jefa' }))
    expect(
      screen.queryByRole('menuitem', { name: 'Ver como este usuario' }),
    ).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')

    await userEvent.click(screen.getByRole('button', { name: 'Acciones: luis' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Ver como este usuario' }))

    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
    expect(
      await screen.findByText('Estás viendo la aplicación como Luis (luis), en solo lectura.'),
    ).toBeInTheDocument()
    // El menú usa los permisos de luis (sin administración) y las peticiones llevan la cabecera.
    expect(screen.queryByRole('link', { name: 'Usuarios' })).not.toBeInTheDocument()
    await waitFor(() => expect(requests.some((r) => r.headers.get('X-View-As') === '2')).toBe(true))
    expect(
      requests
        .filter((r) => new URL(r.url).pathname.startsWith('/api/v1/auth/'))
        .every((r) => !r.headers.has('X-View-As')),
    ).toBe(true)

    await userEvent.click(screen.getByRole('button', { name: 'Salir de «ver como»' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/usuarios'))
    expect(screen.queryByText(/Estás viendo la aplicación como/)).not.toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Usuarios' })).toBeInTheDocument()
  })
})
