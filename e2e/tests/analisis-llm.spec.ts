import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, unique } from './support'

// LLM simulado (e2e/fake-llm): resume las filas visibles y responde «FUGA» si le llega algún
// valor marcado como SECRETO (aquí, solo en la columna que se enmascara).

test('analiza con el LLM un dataset que lo permite, sin enviar columnas enmascaradas', async ({
  page,
  baseURL,
}) => {
  const admin = await adminApi(baseURL!, ADMIN_STATE)
  const nombre = unique('Clientes análisis')
  const tabla = await (
    await admin.post('/api/v1/tables', {
      data: {
        name: nombre,
        columns: [
          { name: 'id', type: 'integer' },
          { name: 'provincia', label: 'Provincia' },
          { name: 'dni', label: 'DNI' },
        ],
        key_columns: ['id'],
      },
    })
  ).json()
  await admin.post(`/api/v1/tables/${tabla.id}/load`, {
    data: {
      rows: [
        { id: 1, provincia: 'Valencia', dni: 'SECRETO-1' },
        { id: 2, provincia: 'Valencia', dni: 'SECRETO-2' },
        { id: 3, provincia: 'Alicante', dni: 'SECRETO-3' },
      ],
    },
  })

  await page.goto(`/tablas/${tabla.id}`)
  await expect(page.getByRole('heading', { name: nombre })).toBeVisible()
  // Sin permitir el envío no se ofrece el análisis.
  await expect(page.getByRole('button', { name: 'Analizar con LLM' })).toHaveCount(0)

  await page.getByRole('tab', { name: 'Seguridad' }).click()
  // Con la política estricta (la de serie), sin decidir no se envía nada.
  await expect(page.getByText(/Política de datos estricta/)).toBeVisible()
  await expect(page.getByRole('radio', { name: 'Según la política (no)' })).toBeChecked()
  await page.getByRole('radio', { name: 'Permitir', exact: true }).check()
  await page.getByRole('combobox', { name: /Columnas enmascaradas/ }).click()
  await page.getByRole('option', { name: 'DNI' }).click()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Guardar envío al LLM' }).click()
  await expect(page.getByText('Envío al LLM guardado')).toBeVisible()

  await page.getByRole('button', { name: 'Analizar con LLM' }).click()
  const dialogo = page.getByRole('dialog', { name: `Análisis con LLM: ${nombre}` })
  await expect(dialogo.getByText(/una muestra de hasta 20 filas/)).toBeVisible()
  await dialogo.getByRole('button', { name: 'Analizar' }).click()
  const analisis = dialogo.getByLabel('Análisis')
  await expect(analisis.getByRole('heading', { name: 'Resumen' })).toBeVisible()
  await expect(analisis.getByText('3 filas')).toBeVisible()
  await expect(dialogo.getByText('FUGA')).toHaveCount(0)
  await expect(dialogo.getByText('Columnas enmascaradas, no enviadas: dni')).toBeVisible()
  await expect(dialogo.getByText('Una muestra de 3 filas')).toBeVisible()
  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/analisis-llm.png` })
  }

  // Queda auditado con lo que se envió.
  const eventos = await (
    await admin.get('/api/v1/audit/events', { params: { action: 'llm.request', limit: 1 } })
  ).json()
  expect(eventos.items[0].detail).toMatchObject({
    use_case: 'analysis',
    rows: 3,
    masked: ['dni'],
    sample_rows: 3,
  })
  await admin.dispose()
})
