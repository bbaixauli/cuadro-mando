import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('descarga los datos de una consulta en Excel, CSV y JSON', async ({ page, baseURL }) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: unique('Roles'),
        connection_id: connection.id,
        sql: 'SELECT name, description FROM app_role',
        columns: [{ name: 'name', label: 'Rol' }],
      },
    })
  ).json()
  expect((await api.post(`/api/v1/queries/${query.id}/run`)).status()).toBe(202)
  await expect
    .poll(
      async () => (await (await api.get(`/api/v1/queries/${query.id}/runs`)).json())[0].status,
      {
        timeout: 30_000,
      },
    )
    .toBe('success')
  await api.dispose()

  await page.goto(`/consultas/${query.id}`)
  await page.getByRole('tab', { name: 'Datos' }).click()
  const tabla = page.getByRole('table', { name: 'Datos' })
  await expect(tabla.getByRole('columnheader', { name: 'Rol' })).toBeVisible()

  const descargar = async (formato: string) => {
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Descargar' }).click()
    await page.getByRole('menuitem', { name: formato, exact: true }).click()
    return download
  }

  const excel = await descargar('Excel (.xlsx)')
  expect(excel.suggestedFilename()).toMatch(/^roles-.*\.xlsx$/)
  const zip = await readFile((await excel.path())!)
  expect(zip.subarray(0, 2).toString()).toBe('PK') // un .xlsx es un ZIP

  const csv = await descargar('CSV')
  expect(csv.suggestedFilename()).toMatch(/\.csv$/)
  const texto = (await readFile((await csv.path())!, 'utf8')).replace(/^\uFEFF/, '')
  expect(texto.split('\r\n')[0]).toBe('Rol,description')

  const json = await descargar('JSON')
  const filas = JSON.parse(await readFile((await json.path())!, 'utf8')) as { name: string }[]
  expect(filas.length).toBeGreaterThan(0)
  expect(filas[0]).toHaveProperty('name')
})
