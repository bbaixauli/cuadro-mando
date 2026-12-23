import { expect, test } from '@playwright/test'

test('el estado del sistema muestra la aplicación, los procesos y las integraciones', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Estado del sistema' }).click()
  await expect(page).toHaveURL('/admin/estado')

  const seccion = (key: string) => page.locator(`[data-section="${key}"]`)
  // Las conexiones de otras pruebas pueden fallar adrede: solo se miran los apartados fijos.
  await expect(seccion('database')).toHaveAttribute('data-status', 'ok', { timeout: 30_000 })
  await expect(seccion('redis')).not.toHaveAttribute('data-status', 'failed')
  await expect(seccion('secrets')).not.toHaveAttribute('data-status', 'failed')
  await expect(seccion('storage')).not.toHaveAttribute('data-status', 'failed')
  // El worker y el planificador del stack laten en Redis.
  await expect(seccion('processes')).toHaveAttribute('data-status', 'ok')
  // LLM simulado (sin clave: aviso) y LDAP de ejemplo, si está.
  await expect(seccion('llm')).not.toHaveAttribute('data-status', 'failed')
  await expect(seccion('ldap')).not.toHaveAttribute('data-status', 'failed')

  await seccion('processes').getByRole('button').first().click()
  await expect(seccion('processes').locator('li[data-step="workers"]')).toContainText('activo')

  await page.getByRole('button', { name: 'Comprobar de nuevo' }).click()
  await expect(seccion('database')).toHaveAttribute('data-status', 'ok')
})
