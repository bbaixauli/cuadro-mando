import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, createStackConnection, unique } from './support'

// El stack de pruebas usa un LLM simulado (e2e/fake-llm): para el asistente de consultas
// devuelve un recuento de la primera tabla de contexto.

test('el asistente propone una consulta que se revisa, se valida y se guarda', async ({
  page,
  baseURL,
}) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const { name: connection } = await createStackConnection(api)

  await page.goto('/consultas/nueva')
  const name = unique('Asistida')
  await page.getByRole('textbox', { name: 'Nombre', exact: true }).fill(name)
  await page.getByRole('combobox', { name: 'Conexión' }).click()
  await page.getByRole('option', { name: connection }).click()

  await page.getByRole('button', { name: 'Asistente' }).click()
  const asistente = page.getByRole('dialog', { name: 'Asistente de consultas' })
  await expect(asistente.getByText(/nunca datos/)).toBeVisible()
  await expect(asistente.getByRole('combobox', { name: 'Esquema' })).toHaveValue('public')
  await asistente.getByRole('combobox', { name: /Tablas de contexto/ }).click()
  await page.keyboard.type('app_user')
  await page.getByRole('option', { name: 'app_user', exact: true }).click()
  await page.keyboard.press('Escape')
  await asistente
    .getByRole('textbox', { name: '¿Qué debe obtener la consulta?' })
    .fill('¿Cuántos usuarios hay?')
  await asistente.getByRole('button', { name: 'Generar' }).click()

  await expect(asistente.getByText('Cuenta las filas de public.app_user.')).toBeVisible()
  await expect(asistente.getByText(/SELECT count\(\*\) AS total/)).toBeVisible()
  await expect(asistente.getByText('Propuesta de e2e-simulado. No se ha ejecutado.')).toBeVisible()
  if (process.env.E2E_SCREENSHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOTS}/asistente-sql.png` })
  }
  await asistente.getByRole('button', { name: 'Usar esta consulta' }).click()
  await expect(asistente).toBeHidden()

  const editor = page.getByRole('textbox', { name: 'Sentencia SQL' })
  await expect(editor).toContainText('FROM public.app_user')
  await page.getByRole('button', { name: 'Validar' }).click()
  await expect(page.getByText('SQL válido')).toBeVisible()
  await page.getByRole('button', { name: 'Vista previa' }).click()
  const resultado = page.getByRole('table', { name: 'Vista previa' })
  await expect(resultado.getByRole('columnheader', { name: /total/ })).toBeVisible()

  await page.getByRole('button', { name: 'Guardar' }).click()
  await expect(page).toHaveURL(/\/consultas\/\d+$/)

  // La petición al LLM queda auditada (modelo y tokens, sin el contenido).
  const eventos = await (
    await api.get('/api/v1/audit/events', { params: { action: 'llm.request', limit: 1 } })
  ).json()
  const [evento] = eventos.items
  expect(evento.detail).toMatchObject({ use_case: 'sql', model: 'e2e-simulado', total_tokens: 120 })
  await api.dispose()
})

test('prueba la conexión con el LLM desde Conexiones', async ({ page }) => {
  await page.goto('/admin/conexiones')
  await page.getByRole('button', { name: 'Probar LLM' }).click()
  const dialogo = page.getByRole('dialog', { name: 'Probar LLM' })
  await expect(dialogo.getByText('El LLM responde')).toBeVisible()
  await expect(dialogo.getByText(/^Modelo e2e-simulado · \d+ ms · 120 tokens$/)).toBeVisible()
  // Pasos: la API lista el modelo configurado y este responde.
  await expect(dialogo.locator('li[data-step="api"]')).toHaveAttribute('data-status', 'ok')
  await expect(dialogo.locator('li[data-step="models"]')).toHaveAttribute('data-status', 'ok')
  await expect(dialogo.locator('li[data-step="chat"]')).toHaveAttribute('data-status', 'ok')
})
