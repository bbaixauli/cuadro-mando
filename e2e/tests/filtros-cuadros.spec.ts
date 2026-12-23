import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('los filtros globales se aplican a varios componentes y se configuran en el editor', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: unique('Ventas filtrables'),
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'fecha', type: 'date', label: 'Fecha' },
          { name: 'importe', type: 'number', label: 'Importe' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  const filas: [number, string, string, number][] = [
    [1, 'Valencia', '2026-03-01', 100],
    [2, 'Valencia', '2026-03-15', 50],
    [3, 'Alicante', '2026-03-20', 30],
    [4, 'Alicante', '2026-04-02', 7],
    [5, 'Castellón', '2026-02-10', 1000],
  ]
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: filas.map(([id, provincia, fecha, importe]) => ({ id, provincia, fecha, importe })),
    },
  })
  const dataset = tabla.dataset_id
  const nombre = unique('Filtros')
  const cuadro = await (
    await admin.post('/api/v1/dashboards', {
      data: {
        name: nombre,
        spec: {
          components: [
            {
              id: 'total',
              type: 'kpi',
              title: 'Importe total',
              position: { x: 0, y: 0, w: 3, h: 3 },
              data: { dataset_id: dataset, measures: [{ func: 'sum', column: 'importe' }] },
            },
            {
              id: 'detalle',
              type: 'table',
              title: 'Por provincia',
              position: { x: 3, y: 0, w: 6, h: 5 },
              data: {
                dataset_id: dataset,
                dimensions: ['provincia'],
                measures: [{ func: 'sum', column: 'importe', label: 'Importe' }],
                sort: [{ column: 'provincia' }],
              },
            },
          ],
          filters: [
            {
              id: 'periodo',
              label: 'Periodo',
              type: 'date_range',
              targets: [
                { component_id: 'total', column: 'fecha' },
                { component_id: 'detalle', column: 'fecha' },
              ],
              default: { from: '2026-03-01', to: '2026-03-31' },
            },
            {
              id: 'provincias',
              label: 'Provincias',
              type: 'values',
              targets: [
                { component_id: 'total', column: 'provincia' },
                { component_id: 'detalle', column: 'provincia' },
              ],
              source: { dataset_id: dataset, column: 'provincia' },
            },
          ],
        },
      },
    })
  ).json()
  await admin.dispose()

  await page.goto(`/cuadros/${cuadro.id}`)
  const barra = page.getByRole('region', { name: 'Filtros' })
  const total = page.getByRole('region', { name: 'Importe total' })
  const detalle = page.getByRole('region', { name: 'Por provincia' })

  // Valor inicial: marzo de 2026.
  await expect(barra.getByRole('textbox', { name: 'Periodo: desde' })).toHaveValue('2026-03-01')
  await expect(total).toContainText('180')
  await expect(detalle.getByRole('row')).toHaveCount(3) // cabecera, Alicante y Valencia

  // Lista de valores con búsqueda: solo Valencia, en los dos componentes.
  const provincias = barra.getByRole('combobox', { name: 'Provincias' })
  await provincias.fill('val')
  await page.getByRole('option', { name: 'Valencia' }).click()
  await expect(total).toContainText('150')
  await expect(detalle.getByRole('row')).toHaveCount(2)
  await expect(detalle.getByRole('cell', { name: 'Valencia' })).toBeVisible()

  // Atajo: todo el año (las ventas son de 2026), sigue filtrado por provincia.
  await barra.getByRole('combobox', { name: 'Periodo' }).click()
  await page.getByRole('option', { name: 'Este año' }).click()
  await expect(barra.getByText(/^Del 1\/1\/26 al /)).toBeVisible()
  await expect(total).toContainText('150')

  // Sin provincia ni fechas: todo.
  await barra.getByRole('combobox', { name: 'Periodo' }).click()
  await page.getByRole('option', { name: 'Todas las fechas' }).click()
  await provincias.press('Backspace')
  await expect(total).toContainText('1187')
  await expect(detalle.getByRole('row')).toHaveCount(4)

  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/filtros.png`, fullPage: true })
  }

  // Restablecer vuelve al valor inicial.
  await barra.getByRole('button', { name: 'Restablecer' }).click()
  await expect(total).toContainText('180')

  // Editor: un rango numérico nuevo se enlaza a mano y se prueba antes de guardar.
  await page.goto(`/cuadros/${cuadro.id}/editar`)
  await page.getByRole('button', { name: 'Filtros (2)' }).click()
  const cajon = page.getByRole('dialog', { name: 'Filtros globales' })
  await cajon.getByRole('button', { name: 'Añadir filtro' }).click()
  await page.getByRole('menuitem', { name: 'Rango numérico' }).click()
  await cajon
    .getByRole('group', { name: 'Rango numérico' })
    .getByRole('textbox', { name: 'Nombre' })
    .fill('Importe')
  // La tarjeta se llama como el filtro.
  const rango = cajon.getByRole('group', { name: 'Importe', exact: true })
  await rango.getByRole('combobox', { name: 'Importe total' }).click()
  await page.getByRole('option', { name: 'Importe (importe)' }).click()
  await cajon.press('Escape')

  const editor = page.getByRole('region', { name: 'Filtros' })
  const minimo = editor.getByRole('textbox', { name: 'Importe: mínimo' })
  await minimo.fill('60')
  await minimo.press('Enter')
  // Marzo con importe ≥ 60: solo la venta de 100.
  await expect(page.getByRole('region', { name: 'Importe total' })).toContainText('100')

  await page.getByRole('button', { name: 'Guardar' }).press('Enter')
  await expect(page.getByText('Cambios guardados')).toBeVisible()
})
