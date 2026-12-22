import { expect, test } from '@playwright/test'
import { ADMIN_STATE, adminApi, ANONYMOUS, unique } from './support'

test.use({ storageState: ANONYMOUS })

test('sin sesión redirige al login', async ({ page }) => {
  await page.goto('/admin/usuarios')

  await expect(page).toHaveURL('/login?next=%2Fadmin%2Fusuarios')
  await expect(page.getByRole('heading', { name: 'Iniciar sesión' })).toBeVisible()
})

test('credenciales incorrectas', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Usuario', { exact: true }).fill('no-existe')
  await page.getByLabel('Contraseña', { exact: true }).fill('incorrecta')
  await page.getByRole('button', { name: 'Entrar' }).click()

  await expect(page.getByRole('alert')).toContainText('Usuario o contraseña incorrectos')
})

test('usuario nuevo: primer acceso con cambio de contraseña, uso y cierre de sesión', async ({
  page,
  baseURL,
}) => {
  const username = unique('e2e')
  const api = await adminApi(baseURL!, ADMIN_STATE)
  const created = await api.post('/api/v1/users', {
    data: { username, display_name: 'Usuaria E2E', password: 'Inicial-E2E-2026' },
  })
  expect(created.status(), await created.text()).toBe(201)
  await api.dispose()

  await page.goto('/')
  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña', { exact: true }).fill('Inicial-E2E-2026')
  await page.getByRole('button', { name: 'Entrar' }).click()

  await expect(page).toHaveURL('/cambiar-password')
  await page.getByLabel('Contraseña actual').fill('Inicial-E2E-2026')
  await page.getByLabel('Contraseña nueva', { exact: true }).fill('Definitiva-E2E-2026')
  await page.getByLabel('Repite la contraseña nueva').fill('Definitiva-E2E-2026')
  await page.getByRole('button', { name: 'Guardar' }).click()

  await expect(page).toHaveURL('/')
  await expect(page.getByRole('button', { name: 'Menú de usuario' })).toContainText('Usuaria E2E')
  // Sin permisos de administración
  await expect(page.getByRole('link', { name: 'Usuarios' })).toHaveCount(0)
  await page.goto('/admin/usuarios')
  await expect(page).toHaveURL('/')

  await page.getByRole('button', { name: 'Menú de usuario' }).click()
  await page.getByRole('menuitem', { name: 'Cerrar sesión' }).click()
  await expect(page).toHaveURL(/\/login/)
  await page.goto('/')
  await expect(page).toHaveURL(/\/login/)

  await page.getByLabel('Usuario', { exact: true }).fill(username)
  await page.getByLabel('Contraseña', { exact: true }).fill('Definitiva-E2E-2026')
  await page.getByRole('button', { name: 'Entrar' }).click()
  await expect(page).toHaveURL('/')
})
