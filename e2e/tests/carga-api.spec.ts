import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

test('un sistema externo carga una tabla con un token y se ve en la aplicación', async ({
  page,
  playwright,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombre = unique('Festivos')
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: nombre,
        columns: [
          { name: 'fecha', type: 'date' },
          { name: 'motivo', required: true },
        ],
        key_columns: ['fecha'],
      },
    })
  ).json()
  const token = await (
    await admin.post('/api/v1/tokens', { data: { name: unique('Carga'), scopes: ['upload'] } })
  ).json()
  await admin.dispose()

  const api = await playwright.request.newContext({
    baseURL: baseURL!,
    storageState: ANONYMOUS,
    extraHTTPHeaders: { Authorization: `Bearer ${token.token}` },
  })
  const mala = await api.post(`/api/v1/tables/${tabla.id}/load`, {
    data: { rows: [{ fecha: '31/02/2026', motivo: 'Imposible' }] },
  })
  expect(mala.status()).toBe(422)
  expect((await mala.json()).error.detail.errors[0]).toMatchObject({ row: 1 })

  const carga = await api.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      mode: 'replace',
      rows: [
        { fecha: '2026-12-25', motivo: 'Navidad' },
        { fecha: '06/01/2027', motivo: 'Reyes' },
      ],
    },
  })
  expect(carga.status()).toBe(200)
  expect(await carga.json()).toEqual({ inserted: 2, updated: 0, deleted: 0 })
  await api.dispose()

  await page.goto(`/tablas/${tabla.id}`)
  const rejilla = page.getByRole('table', { name: 'Filas de la tabla' })
  await expect(rejilla.getByRole('cell', { name: 'Navidad' })).toBeVisible()
  await expect(rejilla.getByRole('cell', { name: '2027-01-06' })).toBeVisible()
})
