import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

test('los inicios de sesión fallidos y los cambios de administración se ven en la auditoría', async ({
  page,
  playwright,
  baseURL,
}) => {
  const username = unique('auditado')
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const created = await api.post('/api/v1/users', {
    data: {
      username,
      display_name: 'Auditado E2E',
      password: 'Auditado-E2E-Clave-2026',
      must_change_password: false,
    },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.dispose()

  // Un intento de login fallido, desde otro «navegador» sin sesión
  const anonimo = await playwright.request.newContext({ baseURL, storageState: ANONYMOUS })
  const fallido = await anonimo.post('/api/v1/auth/login', {
    data: { username, password: 'clave-equivocada' },
  })
  expect(fallido.status()).toBe(401)
  await anonimo.dispose()

  await page.goto('/')
  await page.getByRole('link', { name: 'Auditoría' }).click()
  await expect(page).toHaveURL('/admin/auditoria')
  await page.getByLabel('Filtrar por usuario').fill(username)
  await expect(page.getByText('1 evento', { exact: true })).toBeVisible() // filtro aplicado

  const tabla = page.getByRole('table')
  const fallo = tabla.getByRole('row').filter({ hasText: 'Fallido' })
  await expect(fallo).toContainText('Inicio de sesión')
  await fallo.getByRole('button', { name: /Ver el detalle/ }).click()
  await expect(page.getByText(/invalid_credentials/)).toBeVisible()

  // El alta del usuario la hizo el administrador: se busca por el objeto
  await page.getByLabel('Filtrar por usuario').fill('admin')
  await page.getByRole('combobox', { name: 'Acciones' }).click()
  await page.getByRole('option', { name: 'Alta de usuario' }).click()
  await page.getByRole('heading', { name: 'Auditoría' }).click()
  await expect(tabla.getByRole('row').filter({ hasText: username })).toContainText(
    'Alta de usuario',
  )
})
