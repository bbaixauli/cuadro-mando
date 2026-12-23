import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

test('cada cambio guardado crea una versión; se compara y se restaura una anterior', async ({
  page,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const connection = await createStackConnection(api)
  const query = await (
    await api.post('/api/v1/queries', {
      data: {
        name: unique('Versionada'),
        connection_id: connection.id,
        sql: 'SELECT n FROM generate_series(1, 5) AS n',
      },
    })
  ).json()
  await api.dispose()

  // Cambio desde el editor: crea la versión 2.
  await page.goto(`/consultas/${query.id}`)
  const editor = page.getByRole('textbox', { name: 'Sentencia SQL' })
  await editor.click()
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.type('SELECT n FROM generate_series(1, 10) AS n')
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByText('Consulta guardada')).toBeVisible()

  await page.getByRole('tab', { name: 'Historial' }).click()
  const versiones = page.getByRole('table', { name: 'Versiones' })
  await expect(versiones.getByRole('row')).toHaveCount(3) // cabecera + 2
  await expect(versiones.getByRole('row').nth(1)).toContainText('SQL')
  await expect(page.getByLabel('Línea quitada')).toContainText('generate_series(1, 5)')
  await expect(page.getByLabel('Línea añadida')).toContainText('generate_series(1, 10)')

  await versiones.getByText('v1', { exact: true }).click()
  await page.getByRole('button', { name: 'Restaurar la v1' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Restaurar la versión 1' })
  await dialogo.getByRole('button', { name: 'Restaurar' }).click()
  await expect(page.getByText('Versión 1 restaurada como versión 3')).toBeVisible()
  await expect(versiones.getByRole('row').nth(1)).toContainText('Restaura la v1')

  await page.getByRole('tab', { name: 'SQL' }).click()
  await expect(editor).toContainText('generate_series(1, 5)')
})
