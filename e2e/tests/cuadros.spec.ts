import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

test('crea un cuadro de mando, le da una especificación y lo publica y duplica', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: unique('Ventas'),
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'importe', type: 'number' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: [
        { id: 1, provincia: 'Valencia', importe: 100 },
        { id: 2, provincia: 'Valencia', importe: 50 },
        { id: 3, provincia: 'Alicante', importe: 30 },
      ],
    },
  })

  const nombre = unique('Comercial')
  await page.goto('/cuadros')
  await page.getByRole('button', { name: 'Nuevo cuadro de mando' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Nuevo cuadro de mando' })
  await dialogo.getByRole('textbox', { name: 'Nombre' }).fill(nombre)
  await dialogo.getByRole('button', { name: 'Crear' }).click()
  // Al crearlo se abre el editor, vacío.
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  await expect(page.getByText(/Añade componentes con el botón/)).toBeVisible()

  // Aquí la especificación se guarda por la API (el editor tiene su propia prueba).
  const id = Number(page.url().split('/').at(-2))
  const guardado = await admin.put(`/api/v1/dashboards/${id}`, {
    data: {
      name: nombre,
      revision: 1,
      spec: {
        components: [
          {
            id: 'por-provincia',
            type: 'bar',
            title: 'Importe por provincia',
            position: { x: 0, y: 0, w: 6, h: 4 },
            data: {
              dataset_id: tabla.dataset_id,
              dimensions: ['provincia'],
              measures: [{ func: 'sum', column: 'importe', label: 'Importe' }],
              sort: [{ column: 'm0', desc: true }],
            },
          },
        ],
      },
    },
  })
  expect(guardado.status()).toBe(200)
  await admin.dispose()

  await page.goto(`/cuadros/${id}`)
  const tarjeta = page.getByRole('region', { name: 'Importe por provincia' })
  await expect(
    tarjeta.getByRole('figure', { name: 'Gráfico: Importe por provincia' }),
  ).toBeVisible()
  await tarjeta.getByRole('button', { name: 'Ver como tabla' }).click()
  await expect(tarjeta.getByRole('cell', { name: 'Valencia' })).toBeVisible()
  await expect(tarjeta.getByRole('cell', { name: '150' })).toBeVisible()

  await page.getByRole('button', { name: 'Publicar' }).click()
  await expect(page.getByRole('button', { name: 'Publicar' })).toBeHidden()

  await page.goto('/cuadros')
  const fila = page.getByRole('row').filter({ hasText: nombre })
  await expect(fila.getByText('Publicado')).toBeVisible()
  await fila.getByRole('button', { name: `Acciones de ${nombre}` }).click()
  await page.getByRole('menuitem', { name: 'Duplicar' }).click()
  const duplicar = page.getByRole('dialog', { name: `Duplicar «${nombre}»` })
  await duplicar.getByRole('textbox', { name: 'Nombre' }).fill(`${nombre} (copia)`)
  await duplicar.getByRole('button', { name: 'Duplicar' }).click()
  await expect(page.getByRole('heading', { name: `${nombre} (copia)` })).toBeVisible()
  await expect(page.getByText('Borrador')).toBeVisible()
  await expect(
    page
      .getByRole('region', { name: 'Importe por provincia' })
      .getByRole('figure', { name: 'Gráfico: Importe por provincia' }),
  ).toBeVisible()
})

test('muestra cada tipo de componente con sus datos', async ({ page, baseURL }) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: unique('Ventas mensuales'),
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'mes', type: 'date', label: 'Mes' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'importe', type: 'number', label: 'Importe' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  const provincias = ['Valencia', 'Alicante', 'Castellón']
  const rows = []
  for (let m = 1; m <= 6; m++) {
    for (const [p, provincia] of provincias.entries()) {
      rows.push({
        id: m * 10 + p,
        mes: `2026-0${m}-01`,
        provincia,
        importe: 1000 * (3 - p) + 150 * m + (m % 2) * 200,
      })
    }
  }
  await admin.post(`/api/v1/tables/${tabla.id}/load`, { data: { rows } })
  const dataset = tabla.dataset_id
  const importe = { func: 'sum', column: 'importe', label: 'Importe', format: 'currency:EUR' }
  const nombre = unique('Todos los tipos')
  const cuadro = await (
    await admin.post('/api/v1/dashboards', {
      data: {
        name: nombre,
        spec: {
          row_height: 50,
          components: [
            {
              id: 'total',
              type: 'kpi',
              title: 'Importe del mes',
              position: { x: 0, y: 0, w: 3, h: 3 },
              data: { dataset_id: dataset, dimensions: ['mes'], measures: [importe] },
            },
            {
              id: 'nota',
              type: 'text',
              position: { x: 3, y: 0, w: 3, h: 3 },
              text: '### Notas\n\nVentas **brutas** por provincia, en euros.',
            },
            {
              id: 'reparto',
              type: 'pie',
              title: 'Reparto por provincia',
              position: { x: 6, y: 0, w: 6, h: 6 },
              options: { donut: true },
              data: { dataset_id: dataset, dimensions: ['provincia'], measures: [importe] },
            },
            {
              id: 'evolucion',
              type: 'line',
              title: 'Evolución mensual',
              position: { x: 0, y: 3, w: 6, h: 6 },
              data: {
                dataset_id: dataset,
                dimensions: ['mes', 'provincia'],
                measures: [importe],
              },
            },
            {
              id: 'barras',
              type: 'bar',
              title: 'Importe por mes y provincia',
              position: { x: 6, y: 6, w: 6, h: 6 },
              options: { stacked: true },
              data: {
                dataset_id: dataset,
                dimensions: ['mes', 'provincia'],
                measures: [importe],
              },
            },
            {
              id: 'dinamica',
              type: 'pivot',
              title: 'Provincia por mes',
              position: { x: 0, y: 9, w: 6, h: 5 },
              data: {
                dataset_id: dataset,
                dimensions: ['provincia', 'mes'],
                measures: [importe],
              },
            },
            {
              id: 'detalle',
              type: 'table',
              title: 'Detalle',
              position: { x: 6, y: 12, w: 6, h: 4 },
              data: { dataset_id: dataset, columns: ['mes', 'provincia', 'importe'], limit: 50 },
            },
          ],
        },
      },
    })
  ).json()
  await admin.dispose()

  await page.goto(`/cuadros/${cuadro.id}`)
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  for (const [titulo, trazos] of [
    ['Reparto por provincia', 3], // una porción por provincia
    ['Evolución mensual', 4],
    ['Importe por mes y provincia', 4],
  ] as const) {
    const grafico = page.getByRole('figure', { name: `Gráfico: ${titulo}` })
    await expect(grafico.locator('svg')).toBeVisible()
    expect(await grafico.locator('svg path').count()).toBeGreaterThanOrEqual(trazos)
  }
  // La leyenda de la tarta va en HTML, con la proporción de cada provincia.
  const reparto = page.getByRole('region', { name: 'Reparto por provincia' })
  await expect(reparto.getByRole('listitem')).toHaveCount(3)
  await expect(reparto.getByText(/^Valencia · \d+\s%$/)).toBeVisible()
  const kpi = page.getByRole('region', { name: 'Importe del mes' })
  await expect(kpi.getByText(/frente a/)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Notas' })).toBeVisible()
  const dinamica = page.getByRole('table', { name: 'Datos de Provincia por mes' })
  await expect(dinamica.getByRole('rowheader', { name: 'Total' })).toBeVisible()
  const detalle = page.getByRole('table', { name: 'Datos de Detalle' })
  await expect(detalle.getByRole('row')).toHaveCount(19)

  // La vista de tabla de un gráfico da los mismos datos sin depender del color.
  const barras = page.getByRole('region', { name: 'Importe por mes y provincia' })
  await barras.getByRole('button', { name: 'Ver como tabla' }).click()
  await expect(barras.getByRole('table')).toBeVisible()
  await barras.getByRole('button', { name: 'Ver como gráfico' }).click()

  const capturas = process.env.E2E_SCREENSHOTS
  if (capturas) {
    await page.waitForTimeout(500) // fin de las animaciones de ECharts
    await page.screenshot({ path: `${capturas}/cuadro-claro.png`, fullPage: true })
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.waitForTimeout(800)
    await page.screenshot({ path: `${capturas}/cuadro-oscuro.png`, fullPage: true })
  }
})
