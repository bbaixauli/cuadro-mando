import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

// LLM simulado (e2e/fake-llm): propone un KPI con el número de filas y una tabla de detalle.

test('el asistente propone un cuadro que se abre como borrador en el editor', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombreTabla = unique('Pedidos asistente')
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: nombreTabla,
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'cliente', label: 'Cliente' },
          { name: 'importe', type: 'number', label: 'Importe' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: [
        { id: 1, cliente: 'Ana', importe: 120 },
        { id: 2, cliente: 'Luis', importe: 80 },
        { id: 3, cliente: 'Marta', importe: 40 },
      ],
    },
  })
  await admin.dispose()

  await page.goto('/cuadros')
  await page.getByRole('button', { name: 'Con el asistente' }).click()
  const asistente = page.getByRole('dialog', { name: 'Asistente de cuadros de mando' })
  await asistente.getByRole('combobox', { name: /Datasets/ }).click()
  await page.keyboard.type(nombreTabla)
  await page.getByRole('option', { name: nombreTabla, exact: true }).click()
  await page.keyboard.press('Escape')
  await asistente
    .getByRole('textbox', { name: '¿Qué debe mostrar el cuadro?' })
    .fill('Resumen de pedidos con el detalle')
  await asistente.getByRole('button', { name: 'Generar' }).click()

  await expect(
    asistente.getByText('Un indicador con el número de filas y una tabla con el detalle.'),
  ).toBeVisible()
  const componentes = asistente.getByRole('list', { name: 'Componentes propuestos' })
  await expect(componentes.getByText('Indicador (KPI)')).toBeVisible()
  await expect(componentes.getByText('Detalle')).toBeVisible()
  const nombre = asistente.getByRole('textbox', { name: 'Nombre' })
  await expect(nombre).toHaveValue(`Resumen de ${nombreTabla}`)
  const cuadro = unique('Asistido')
  await nombre.fill(cuadro)
  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/asistente-cuadros.png` })
  }
  await asistente.getByRole('button', { name: 'Crear borrador y abrir en el editor' }).click()

  await expect(page).toHaveURL(/\/cuadros\/\d+\/editar$/)
  await expect(
    page.getByRole('region', { name: 'Filas' }).getByText('3', { exact: true }),
  ).toBeVisible()
  const detalle = page.getByRole('region', { name: 'Detalle' })
  await expect(detalle.getByRole('cell', { name: 'Marta' })).toBeVisible()

  await page.goto('/cuadros')
  const fila = page.getByRole('row').filter({ hasText: cuadro })
  await expect(fila.getByText('Borrador')).toBeVisible()
})
