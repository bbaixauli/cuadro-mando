import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, expectAccessible } from './support'

/**
 * Administración → Configuración (#98). La configuración es global y las pruebas corren en
 * paralelo: solo se cambia la caducidad de las exportaciones (no la usa ninguna otra prueba) y al
 * final se restablece su grupo.
 */

test('cambia un valor, se aplica y queda en la auditoría', async ({ page, baseURL }) => {
  const api = await adminApi(baseURL!, ADMIN_STATE)
  try {
    await page.goto('/admin/configuracion?grupo=datasets')
    await expect(page.getByRole('heading', { level: 1, name: 'Configuración' })).toBeVisible()
    await expect(page.getByRole('tab', { name: 'Datasets y descargas' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    const caducidad = page.getByLabel('Caducidad de las exportaciones (horas)', { exact: true })
    await caducidad.fill('48')
    await page.getByRole('button', { name: 'Guardar', exact: true }).click()
    await expect(page.getByText('Configuración guardada.')).toBeVisible()

    await page.reload()
    await expect(caducidad).toHaveValue('48')
    const ajustes = await (await api.get('/api/v1/settings')).json()
    const datasets = ajustes.find((g: { group: string }) => g.group === 'datasets')
    const campo = datasets.fields.find((f: { name: string }) => f.name === 'export_ttl_hours')
    expect([campo.value, campo.source]).toEqual([48, 'admin'])
    const eventos = await (
      await api.get('/api/v1/audit/events', { params: { action: 'settings.update', limit: 5 } })
    ).json()
    expect(JSON.stringify(eventos.items[0].detail)).toContain('export_ttl_hours')
  } finally {
    await api.delete('/api/v1/settings/datasets')
    await api.dispose()
  }
})

for (const scheme of ['light', 'dark'] as const) {
  test(`LLM: modelos del servidor y prueba con los valores del formulario (${scheme})`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: scheme })
    await page.goto('/admin/configuracion?grupo=llm')
    await expect(page.getByRole('heading', { level: 1, name: 'Configuración' })).toBeVisible()
    // La clave no se muestra nunca.
    await expect(page.getByLabel('Clave', { exact: true })).toHaveValue('')

    await page.getByRole('button', { name: 'Cargar modelos del servidor' }).click()
    await expect(page.getByText(/^2 modelos del servidor/)).toBeVisible()
    const modelo = page.getByRole('combobox', { name: 'Modelo por defecto' })
    await modelo.click()
    await expect(page.getByRole('option', { name: /e2e-grande/ })).toBeVisible()
    await page.keyboard.press('Escape')
    await expectAccessible(page, `configuración del LLM (${scheme})`)

    await page.getByRole('button', { name: 'Probar con estos valores' }).click()
    const dialogo = page.getByRole('dialog')
    await dialogo.getByRole('button', { name: 'Probar' }).click()
    // Con aviso: el stack de pruebas no tiene clave del LLM.
    await expect(dialogo.getByRole('alert', { name: /^El LLM responde/ })).toBeVisible()
    await expect(dialogo.getByText(/Límites: e2e \(entrada 128000, salida 8192\)/)).toBeVisible()
    await expectAccessible(page, `prueba del LLM (${scheme})`)
  })
}
