import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('planifica una consulta y la ejecuta ahora con el worker', async ({ page, baseURL }) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const created = await api.post('/api/v1/queries', {
    data: {
      name: unique('Roles'),
      connection_id: connection.id,
      sql: 'SELECT name FROM app_role',
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  const query = await created.json()
  await api.dispose()

  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Planificación' }).click()
  await expect(page.getByText('La consulta no está planificada')).toBeVisible()

  await page.getByRole('combobox', { name: 'Frecuencia' }).click()
  await page.getByRole('option', { name: 'Cada hora' }).click()
  await page.getByRole('button', { name: 'Guardar planificación' }).click()
  await expect(page.getByText(/^Próxima ejecución:/)).toBeVisible()

  await page.getByRole('button', { name: 'Ejecutar ahora' }).click()
  const historial = page.getByRole('table', { name: 'Historial de ejecuciones' })
  // El worker del stack recoge la ejecución; el historial se refresca solo.
  await expect(historial.getByText('Correcta')).toBeVisible({ timeout: 30_000 })
  await expect(historial.getByText('Manual (admin)')).toBeVisible()
})
