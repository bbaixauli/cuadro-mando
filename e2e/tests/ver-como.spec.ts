import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('un administrador ve la aplicación como otro usuario, con su seguridad de datos', async ({
  page,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: unique('Ver como'),
        connection_id: connection.id,
        sql: 'SELECT username, display_name FROM app_user',
      },
    })
  ).json()
  const role = await (await api.post('/api/v1/roles', { data: { name: unique('Vistos') } })).json()
  const username = unique('visto')
  const created = await api.post('/api/v1/users', {
    data: {
      username,
      display_name: `Visto ${username}`,
      password: 'Ver-Como-E2E-Clave-2026',
      must_change_password: false,
      role_ids: [role.id],
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.put(`/api/v1/sharing/query/${query.id}/roles/${role.id}`, {
    data: { permissions: ['view'] },
  })
  expect((await api.post(`/api/v1/queries/${query.id}/run`)).status()).toBe(202)
  await expect
    .poll(
      async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0].status,
      { timeout: 30_000 },
    )
    .toBe('success')
  await api.dispose()

  // Cada usuario solo ve su fila.
  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Seguridad' }).click()
  await page.getByRole('switch', { name: 'Activar la seguridad de fila' }).check()
  await page.getByRole('button', { name: 'Añadir regla', exact: true }).click()
  await page.getByRole('combobox', { name: 'Columna de la regla 1' }).click()
  await page.getByRole('option', { name: 'username' }).click()
  await page.getByRole('button', { name: 'Guardar seguridad' }).click()
  await expect(page.getByText('Seguridad guardada')).toBeVisible()

  await page.goto('/admin/usuarios')
  await page.getByPlaceholder('Buscar por usuario o nombre').fill(username)
  await page.getByRole('button', { name: `Acciones: ${username}` }).click()
  await page.getByRole('menuitem', { name: 'Ver como este usuario' }).click()
  await expect(page.getByText(/Estás viendo la aplicación como Visto/)).toBeVisible()
  // Sin administración en el menú: son los permisos del usuario visto.
  const menu = page.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu.getByRole('link', { name: 'Usuarios' })).toHaveCount(0)

  await page.goto(`/consultas/${query.id}`)
  await expect(page.getByRole('tab', { name: 'Seguridad' })).toHaveCount(0)
  await page.getByRole('tab', { name: 'Datos' }).click()
  const tabla = page.getByRole('table', { name: 'Datos' })
  await expect(tabla.getByRole('cell', { name: username, exact: true }).first()).toBeVisible()
  await expect(tabla.getByRole('row')).toHaveCount(2) // cabecera + su fila
  await expect(page.getByText(/Estás viendo la aplicación como Visto/)).toBeVisible()

  await page.getByRole('button', { name: 'Salir de «ver como»' }).click()
  await expect(page).toHaveURL(/\/admin\/usuarios$/)
  await expect(page.getByText(/Estás viendo la aplicación como/)).toHaveCount(0)
  await expect(menu.getByRole('link', { name: 'Usuarios' })).toBeVisible()
})
