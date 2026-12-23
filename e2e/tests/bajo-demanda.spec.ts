import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, createStackConnection, unique } from './support'

test('un usuario con permiso de ejecución lanza una consulta bajo demanda', async ({
  page,
  browser,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: { name: unique('Bajo demanda'), connection_id: connection.id, sql: 'SELECT 1 AS uno' },
    })
  ).json()
  const role = await (
    await api.post('/api/v1/roles', { data: { name: unique('Ejecutores') } })
  ).json()
  const username = unique('ejecutor')
  const password = 'Ejecutor-E2E-Clave-2026'
  const user = await api.post('/api/v1/users', {
    data: {
      username,
      display_name: 'Ejecutor E2E',
      password,
      must_change_password: false,
      role_ids: [role.id],
    },
  })
  expect(user.status(), await user.text()).toBe(201)
  const share = await api.put(`/api/v1/sharing/query/${query.id}/roles/${role.id}`, {
    data: { permissions: ['execute'] },
  })
  expect(share.status(), await share.text()).toBe(200)
  await api.dispose()

  // Quien edita la consulta activa la ejecución bajo demanda.
  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Planificación' }).click()
  await page.getByRole('switch', { name: 'Permitir ejecución bajo demanda' }).check()
  await page.getByRole('button', { name: 'Aplicar' }).click()
  await expect(page.getByText('Ejecución bajo demanda actualizada')).toBeVisible()

  const context = await browser.newContext({ storageState: ANONYMOUS })
  const ejecutor = await context.newPage()
  await ejecutor.goto('/login')
  await ejecutor.getByLabel('Usuario', { exact: true }).fill(username)
  await ejecutor.getByLabel('Contraseña', { exact: true }).fill(password)
  await ejecutor.getByRole('button', { name: 'Entrar' }).click()
  await expect(ejecutor.getByRole('navigation', { name: 'Menú principal' })).toBeVisible()

  await ejecutor.goto(`/consultas/${query.id}`)
  await ejecutor.getByRole('tab', { name: 'Planificación' }).click()
  await expect(ejecutor.getByRole('button', { name: 'Guardar planificación' })).toHaveCount(0)
  await ejecutor.getByRole('button', { name: 'Ejecutar ahora' }).click()
  const historial = ejecutor.getByRole('table', { name: 'Historial de ejecuciones' })
  await expect(historial.getByText(`Bajo demanda (${username})`)).toBeVisible()
  await expect(historial.getByText('Correcta')).toBeVisible({ timeout: 30_000 })

  // El intervalo mínimo impide repetirla enseguida.
  await ejecutor.getByRole('button', { name: 'Ejecutar ahora' }).click()
  await expect(ejecutor.getByText(/Se ha ejecutado hace poco/)).toBeVisible()
  await context.close()
})
