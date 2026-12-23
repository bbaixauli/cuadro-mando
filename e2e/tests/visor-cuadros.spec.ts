import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('el visor comparte los filtros por la URL, descarga datos, actualiza y se audita', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: unique('Ventas visor'),
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'importe', type: 'number', label: 'Importe' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: [
        { id: 1, provincia: 'Valencia', importe: 100 },
        { id: 2, provincia: 'Alicante', importe: 30 },
        { id: 3, provincia: 'Castellón', importe: 1000 },
      ],
    },
  })
  const cuadro = await (
    await admin.post('/api/v1/dashboards', {
      data: {
        name: unique('Visor'),
        spec: {
          components: [
            {
              id: 'detalle',
              type: 'table',
              title: 'Por provincia',
              position: { x: 0, y: 0, w: 6, h: 5 },
              data: {
                dataset_id: tabla.dataset_id,
                dimensions: ['provincia'],
                measures: [{ func: 'sum', column: 'importe', label: 'Importe' }],
                sort: [{ column: 'provincia' }],
              },
            },
          ],
          filters: [
            {
              id: 'zona',
              label: 'Provincias',
              type: 'values',
              targets: [{ component_id: 'detalle', column: 'provincia' }],
              source: { dataset_id: tabla.dataset_id, column: 'provincia' },
            },
          ],
        },
      },
    })
  ).json()
  expect((await admin.post(`/api/v1/dashboards/${cuadro.id}/publish`)).status()).toBe(200)

  // Elegir un valor lo deja en la URL.
  await page.goto(`/cuadros/${cuadro.id}`)
  const detalle = page.getByRole('region', { name: 'Por provincia' })
  await expect(detalle.getByRole('row')).toHaveCount(4)
  await expect(page.getByText(/^Datos del \d/)).toBeVisible()
  await page.getByRole('region', { name: 'Filtros' }).getByRole('combobox').fill('Ali')
  await page.getByRole('option', { name: 'Alicante' }).click()
  await expect(detalle.getByRole('row')).toHaveCount(2)
  await expect(page).toHaveURL(/f\.zona=/)

  // Quien abre el enlace ve lo mismo.
  const enlace = page.url()
  const otra = await page.context().newPage()
  await otra.goto(enlace)
  await expect(otra.getByRole('region', { name: 'Por provincia' }).getByRole('row')).toHaveCount(2)
  await expect(otra.getByRole('region', { name: 'Filtros' })).toContainText('Alicante')
  await otra.close()

  // Descarga del componente con el filtro aplicado.
  await detalle.getByRole('button', { name: 'Descargar los datos de Por provincia' }).click()
  const [descarga] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('menuitem', { name: 'CSV' }).click(),
  ])
  expect(descarga.suggestedFilename()).toMatch(/^visor-.*-por-provincia-\d{8}-\d{4}\.csv$/)
  const csv = await readFile((await descarga.path())!, 'utf-8')
  expect(
    csv
      .replace(/^\uFEFF/, '')
      .trim()
      .split(/\r?\n/),
  ).toEqual(['Provincia;Importe', 'Alicante;30.0'])

  // Actualizar, actualización automática y pantalla completa.
  await page.getByRole('button', { name: 'Actualizar los datos' }).click()
  await page.getByRole('button', { name: 'Actualización automática' }).click()
  await page.getByRole('menuitem', { name: 'Cada 5 minutos' }).click()
  await expect(page).toHaveURL(/actualizar=5/)
  await page.getByRole('button', { name: 'Pantalla completa' }).click()
  await expect(page.getByRole('button', { name: 'Salir de pantalla completa' })).toBeVisible()
  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/visor.png` })
  }
  await page.getByRole('button', { name: 'Salir de pantalla completa' }).click()
  await expect(page.getByRole('button', { name: 'Pantalla completa' })).toBeVisible()

  // Ver la versión publicada y descargar quedan en la auditoría.
  const eventos = await (
    await admin.get('/api/v1/audit/events', {
      params: { object_type: 'dashboard', object_id: String(cuadro.id) },
    })
  ).json()
  const acciones = eventos.items.map((e: { action: string }) => e.action)
  expect(acciones).toContain('dashboard.view')
  expect(acciones).toContain('dashboard.export')
  await admin.dispose()
})
