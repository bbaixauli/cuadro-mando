import { expect, type Page, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

async function elegir(
  page: Page,
  panel: ReturnType<Page['getByRole']>,
  campo: string,
  opcion: string,
) {
  await panel.getByRole('combobox', { name: campo }).click()
  await page.getByRole('option', { name: opcion, exact: true }).click()
}

test('crea un cuadro de mando completo con el editor', async ({ page, baseURL }) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombreTabla = unique('Ventas editor')
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: nombreTabla,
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
        { id: 1, provincia: 'Valencia', importe: 120 },
        { id: 2, provincia: 'Alicante', importe: 80 },
        { id: 3, provincia: 'Castellón', importe: 40 },
      ],
    },
  })
  await admin.dispose()

  const nombre = unique('Editor')
  await page.goto('/cuadros')
  await page.getByRole('button', { name: 'Nuevo cuadro de mando' }).click()
  await page.getByRole('dialog').getByRole('textbox', { name: 'Nombre' }).fill(nombre)
  await page.getByRole('dialog').getByRole('button', { name: 'Crear' }).click()
  await expect(page).toHaveURL(/\/cuadros\/\d+\/editar$/)

  // KPI: total de importe.
  await page.getByRole('button', { name: 'Añadir', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Indicador (KPI)' }).click()
  let panel = page.getByRole('complementary')
  await panel.getByRole('textbox', { name: 'Título' }).fill('Total')
  await elegir(page, panel, 'Dataset', nombreTabla)
  await elegir(page, panel, 'Cálculo de la medida 1', 'Suma')
  await elegir(page, panel, 'Columna de la medida 1', 'Importe (importe)')
  await panel.getByRole('combobox', { name: 'Formato de la medida 1' }).click()
  await page.getByRole('option', { name: 'Euros' }).click()
  const kpi = page.getByRole('region', { name: 'Total' })
  await expect(kpi.getByText(/240,00/)).toBeVisible()

  // Barras por provincia (hereda el dataset del componente seleccionado).
  await page.getByRole('button', { name: 'Añadir', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Barras' }).click()
  panel = page.getByRole('complementary')
  await panel.getByRole('textbox', { name: 'Título' }).fill('Por provincia')
  await elegir(page, panel, 'Dimensiones', 'Provincia (provincia)')
  await page.keyboard.press('Escape')
  const barras = page.getByRole('region', { name: 'Por provincia' })
  await expect(barras.getByRole('figure', { name: 'Gráfico: Por provincia' })).toBeVisible()

  // Texto, que luego se quita y se recupera con deshacer.
  await page.getByRole('button', { name: 'Añadir', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Texto' }).click()
  panel = page.getByRole('complementary')
  await panel.getByRole('textbox', { name: 'Texto' }).fill('## Resumen\n\nDatos de prueba')
  await expect(page.getByRole('heading', { name: 'Resumen' })).toBeVisible()
  await page.getByRole('button', { name: 'Quitar text-1' }).click()
  await expect(page.getByRole('heading', { name: 'Resumen' })).toBeHidden()
  await page.getByRole('button', { name: 'Deshacer (Ctrl+Z)' }).click()
  await expect(page.getByRole('heading', { name: 'Resumen' })).toBeVisible()

  // Arrastrar el KPI por su asa a la derecha.
  const asa = page.getByRole('button', { name: 'Mover Total' })
  const caja = (await asa.boundingBox())!
  await page.mouse.move(caja.x + caja.width / 2, caja.y + caja.height / 2)
  await page.mouse.down()
  await page.mouse.move(caja.x + 600, caja.y + 10, { steps: 12 })
  await page.mouse.up()
  // Fuera de las notificaciones: al pasar por encima no se cierran solas y tapan la barra.
  await page.mouse.move(10, 700)

  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page.getByText('Cambios guardados')).toBeVisible()
  const id = Number(page.url().split('/').at(-2))
  const guardado = await (await page.request.get(`/api/v1/dashboards/${id}?draft=true`)).json()
  const posiciones = Object.fromEntries(
    guardado.spec.components.map((c: { id: string; position: { x: number } }) => [
      c.id,
      c.position.x,
    ]),
  )
  expect(Object.keys(posiciones).sort()).toEqual(['bar-1', 'kpi-1', 'text-1'])
  expect(posiciones['kpi-1']).toBeGreaterThan(0)

  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/editor.png`, fullPage: true })
  }

  // Con teclado: la notificación de «guardado» puede tapar el botón.
  await page.getByRole('button', { name: 'Publicar' }).press('Enter')
  await expect(page.getByText('Cuadro de mando publicado')).toBeVisible()
  await page.getByRole('link', { name: 'Ver', exact: true }).press('Enter')
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Total' }).getByText(/240,00/)).toBeVisible()
})
