import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('define la retención de una consulta y muestra por qué se conserva cada resultado', async ({
  page,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: { name: unique('Retención'), connection_id: connection.id, sql: 'SELECT 1 AS uno' },
    })
  ).json()
  for (let i = 0; i < 2; i++) {
    const run = await api.post(`/api/v1/queries/${query.id}/run`, { data: { values: {} } })
    expect(run.status(), await run.text()).toBe(202)
    await expect
      .poll(
        async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0]?.status,
        {
          timeout: 60_000,
        },
      )
      .toBe('success')
  }
  await api.dispose()

  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Planificación' }).click()
  const historial = page.getByRole('table', { name: 'Historial de ejecuciones' })
  await expect(historial.getByRole('row')).toHaveCount(3)
  await expect(historial.getByRole('row').nth(1)).toContainText('Últimos')

  // Solo el último y el último de cada día: los dos resultados son de hoy, queda uno.
  await page.getByRole('switch', { name: 'Usar la retención general' }).uncheck()
  await page.getByRole('textbox', { name: 'Últimos' }).fill('1')
  await page.getByRole('textbox', { name: 'Días', exact: true }).fill('7')
  await page.getByRole('button', { name: 'Aplicar retención' }).click()
  await expect(page.getByText('Retención actualizada')).toBeVisible()
  await expect(historial.getByRole('row')).toHaveCount(2)
  await expect(historial.getByRole('row').nth(1)).toContainText('ÚltimosDiaria')
})

test('consulta un resultado anterior desde la pestaña Datos', async ({ page, baseURL }) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: unique('Históricos'),
        connection_id: connection.id,
        sql: 'SELECT n FROM generate_series(1, :hasta) AS n',
        parameters: [{ name: 'hasta', type: 'integer', default: 3 }],
      },
    })
  ).json()
  for (const hasta of [3, 5]) {
    const run = await api.post(`/api/v1/queries/${query.id}/run`, { data: { values: { hasta } } })
    expect(run.status(), await run.text()).toBe(202)
    await expect
      .poll(
        async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0]?.status,
        { timeout: 60_000 },
      )
      .toBe('success')
  }
  await api.dispose()

  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Datos' }).click()
  await expect(page.getByText(/· 5 filas\./)).toBeVisible()

  await page.getByRole('combobox', { name: 'Resultado' }).click()
  await page.getByRole('option', { name: /3 filas/ }).click()
  await expect(page.getByText('Estás viendo un resultado anterior', { exact: false })).toBeVisible()
  await expect(page.getByText(/· 3 filas\./)).toBeVisible()
  await expect(page.getByRole('table', { name: 'Datos' }).getByRole('row')).toHaveCount(4)
})
