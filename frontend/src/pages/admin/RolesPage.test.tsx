import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Permission } from '../../api/auth'
import type { RoleDetail } from '../../api/roles'
import {
  ALL_PERMISSIONS,
  jsonResponse,
  makeUser,
  mockFetch,
  renderApp,
  sessionHandlers,
} from '../../test/render'

const catalog = {
  permissions: ALL_PERMISSIONS,
  object_types: ['query', 'dataset', 'dashboard', 'table'],
  object_permissions: ['view', 'edit', 'execute', 'download'],
}

function role(overrides: Partial<RoleDetail> = {}): RoleDetail {
  return {
    id: 1,
    name: 'Analistas',
    description: 'Crean consultas',
    permissions: ['queries.create'],
    ldap_groups: [],
    user_count: 2,
    grants: [],
    ...overrides,
  }
}

function rolesApi(roles: RoleDetail[], permissions: Permission[] | 'superuser' = 'superuser') {
  const user = permissions === 'superuser' ? makeUser({ is_superuser: true }) : makeUser({ id: 5 })
  return {
    ...sessionHandlers(user, permissions === 'superuser' ? [] : permissions),
    'GET /api/v1/roles/catalog': () => jsonResponse(catalog),
    'GET /api/v1/roles': () => jsonResponse(roles.map((r) => ({ ...r, grants: undefined }))),
  }
}

describe('administración de roles', () => {
  it('lista los roles con sus permisos', async () => {
    mockFetch(rolesApi([role(), role({ id: 2, name: 'Lectores', permissions: [], user_count: 0 })]))
    renderApp({ path: '/admin/roles' })

    const fila = (await screen.findByText('Analistas')).closest('tr')!
    expect(within(fila).getByText('Crear consultas')).toBeInTheDocument()
    expect(within(fila).getByText('2')).toBeInTheDocument()
    const lectores = screen.getByText('Lectores').closest('tr')!
    expect(within(lectores).getByText('Sin permisos globales')).toBeInTheDocument()
  })

  it('crea un rol con permisos', async () => {
    const requests = mockFetch({
      ...rolesApi([]),
      'POST /api/v1/roles': () => jsonResponse(role(), 201),
    })
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo rol' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), ' Auditores ')
    await userEvent.click(await within(dialog).findByLabelText('Ver auditoría'))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Rol creado')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toEqual({
      name: 'Auditores',
      description: null,
      permissions: ['audit.view'],
      ldap_groups: [],
    })
  })

  it('con LDAP activo asigna grupos del directorio al rol', async () => {
    const requests = mockFetch({
      ...rolesApi([role({ ldap_groups: ['cn=ventas,ou=grupos,dc=example,dc=org'] })]),
      '/api/v1/info': () =>
        jsonResponse({
          name: 'cuadro-mando',
          version: '1',
          environment: 'test',
          ldap_enabled: true,
        }),
      'POST /api/v1/roles': () => jsonResponse(role(), 201),
    })
    renderApp({ path: '/admin/roles' })

    expect(await screen.findByText('LDAP: cn=ventas,ou=grupos,dc=example,dc=org')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo rol' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Dirección')
    await userEvent.type(
      within(dialog).getByRole('combobox', { name: 'Grupos LDAP' }),
      'direccion,',
    )
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Rol creado')).toBeInTheDocument()
    const post = requests.find((r) => r.method === 'POST')
    expect(await post?.json()).toMatchObject({ name: 'Dirección', ldap_groups: ['direccion'] })
  })

  it('solo deja marcar los permisos que uno tiene', async () => {
    mockFetch(rolesApi([], ['roles.manage', 'audit.view']))
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo rol' })

    expect(await within(dialog).findByLabelText('Ver auditoría')).toBeEnabled()
    expect(within(dialog).getByLabelText('Gestionar usuarios')).toBeDisabled()
  })

  it('muestra el error si el nombre está repetido', async () => {
    mockFetch({
      ...rolesApi([]),
      'POST /api/v1/roles': () =>
        jsonResponse(
          { error: { code: 'role_exists', message: 'Ya existe un rol con ese nombre' } },
          409,
        ),
    })
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Nuevo rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Nuevo rol' })
    await userEvent.type(within(dialog).getByLabelText('Nombre'), 'Analistas')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'Ya existe un rol con ese nombre',
    )
  })

  it('edita un rol y quita sus permisos sobre objetos', async () => {
    let detalle = role({
      grants: [{ object_type: 'dashboard', object_id: 7, permissions: ['view', 'download'] }],
    })
    const requests = mockFetch({
      ...rolesApi([detalle]),
      'GET /api/v1/roles/1': () => jsonResponse(detalle),
      'PUT /api/v1/roles/1/grants/dashboard/7': () => {
        detalle = { ...detalle, grants: [] }
        return jsonResponse({ object_type: 'dashboard', object_id: 7, permissions: [] })
      },
      'PATCH /api/v1/roles/1': () => jsonResponse({ ...detalle, name: 'Analistas de datos' }),
    })
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Analistas' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Editar rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Editar rol' })
    expect(await within(dialog).findByText('Cuadro de mando')).toBeInTheDocument()
    expect(within(dialog).getByText('Descargar')).toBeInTheDocument()

    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Quitar permisos sobre Cuadro de mando 7' }),
    )
    expect(
      await within(dialog).findByText('Este rol no tiene permisos sobre objetos.'),
    ).toBeVisible()
    const put = requests.find((r) => r.method === 'PUT')
    expect(await put?.json()).toEqual({ permissions: [] })

    const nombre = within(dialog).getByLabelText('Nombre')
    await userEvent.clear(nombre)
    await userEvent.type(nombre, 'Analistas de datos')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Guardar' }))

    expect(await screen.findByText('Rol actualizado')).toBeInTheDocument()
    const patch = requests.find((r) => r.method === 'PATCH')
    expect(await patch?.json()).toEqual({
      name: 'Analistas de datos',
      description: 'Crean consultas',
      permissions: ['queries.create'],
      ldap_groups: [],
    })
  })

  it('borra un rol tras confirmar', async () => {
    const requests = mockFetch({
      ...rolesApi([role()]),
      'DELETE /api/v1/roles/1': () => new Response(null, { status: 204 }),
    })
    renderApp({ path: '/admin/roles' })

    await userEvent.click(await screen.findByRole('button', { name: 'Acciones: Analistas' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Borrar rol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Borrar rol' })
    expect(dialog).toHaveTextContent('Se quitará a 2 usuario(s)')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Borrar' }))

    await waitFor(() => expect(requests.some((r) => r.method === 'DELETE')).toBe(true))
    expect(await screen.findByText('Rol borrado')).toBeInTheDocument()
  })
})
