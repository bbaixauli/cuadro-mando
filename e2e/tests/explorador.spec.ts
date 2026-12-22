import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('explora el esquema de una conexión', async ({ page, baseURL }) => {
  // Conexión al PostgreSQL del propio stack: su esquema public tiene las tablas de la aplicación.
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const server = await (
    await api.post('/api/v1/db-servers', {
      data: {
        name: unique('PG'),
        engine: 'postgresql',
        host: 'postgres',
        database: 'cuadro_mando',
      },
    })
  ).json()
  const credential = await (
    await api.post('/api/v1/db-credentials', {
      data: { name: unique('Cred'), username: 'cuadro_mando', password: 'cuadro_mando' },
    })
  ).json()
  const name = unique('Explorar')
  const created = await api.post('/api/v1/connections', {
    data: { name, server_id: server.id, credential_id: credential.id, default_schema: 'public' },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.dispose()

  await page.goto('/admin/conexiones')
  await page.getByRole('button', { name: `Acciones: ${name}` }).click()
  await page.getByRole('menuitem', { name: 'Explorar esquema' }).click()

  const panel = page.getByRole('dialog', { name: `Explorar esquema: ${name}` })
  await expect(panel.getByRole('combobox', { name: 'Esquema' })).toHaveValue('public')
  await panel.getByLabel('Buscar tabla o columna').fill('app_user')
  const tabla = panel.getByText('app_user', { exact: true })
  await expect(tabla).toBeVisible()
  await tabla.click()
  await expect(panel.getByText('username', { exact: true })).toBeVisible()
  await expect(panel.getByText(/^character varying\(100\)/).first()).toBeVisible()

  await panel.getByRole('button', { name: 'Volver a leer de la base de datos' }).click()
  await expect(tabla).toBeVisible()
})
