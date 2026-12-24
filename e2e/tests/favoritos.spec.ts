import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('marca una tabla como favorita en su cabecera y la filtra en el listado', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombre = unique('Calles')
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: { name: nombre, columns: [{ name: 'codigo' }], key_columns: ['codigo'] },
    })
  ).json()

  await page.goto(`/tablas/${tabla.id}`)
  await page.getByRole('button', { name: `Añadir a favoritos: ${nombre}` }).click()
  await expect(
    page.getByRole('button', { name: `Quitar de favoritos: ${nombre}` }),
  ).toHaveAttribute('aria-pressed', 'true')

  // En el listado sigue marcada y el filtro deja solo los favoritos.
  await page.goto('/tablas')
  await page.getByRole('switch', { name: 'Solo favoritos' }).check()
  const filas = page.getByRole('table').getByRole('row')
  await expect(page.getByRole('link', { name: nombre })).toBeVisible()
  for (const fila of await filas.all()) {
    if (await fila.getByRole('columnheader').count()) continue
    await expect(fila.getByRole('button', { name: /^Quitar de favoritos: / })).toBeVisible()
  }

  // Al quitarla desaparece del filtro.
  await page.getByRole('button', { name: `Quitar de favoritos: ${nombre}` }).click()
  await expect(page.getByRole('link', { name: nombre })).toHaveCount(0)
  await admin.delete(`/api/v1/tables/${tabla.id}`)
})
