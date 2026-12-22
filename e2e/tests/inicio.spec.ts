import { expect, test } from '@playwright/test'

/** Las pruebas que necesitan la API solo se ejecutan contra el stack completo (E2E_BASE_URL). */
const withBackend = !!process.env.E2E_BASE_URL

test('la página de inicio muestra la cabecera y el menú', async ({ page }) => {
  await page.goto('/')

  await expect(page).toHaveTitle('Cuadro de mando')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Cuadro de mando')
  await expect(
    page.getByRole('navigation', { name: 'Menú principal' }).getByRole('link', { name: 'Inicio' }),
  ).toBeVisible()
})

test('las rutas desconocidas muestran la página 404', async ({ page }) => {
  await page.goto('/no/existe')

  await expect(page.getByRole('heading', { name: 'Página no encontrada' })).toBeVisible()
  await page.getByRole('link', { name: 'Volver al inicio' }).click()
  await expect(page).toHaveURL('/')
})

test('muestra la versión y el estado del sistema', async ({ page }) => {
  test.skip(!withBackend, 'requiere el backend (E2E_BASE_URL)')
  await page.goto('/')

  await expect(page.getByTestId('app-version')).toContainText('Versión')
  await expect(page.getByText('Disponible')).toHaveCount(2)
})

test('el menú se despliega en móvil', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/no/existe')

  const menu = page.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu).not.toBeInViewport()
  await page.getByRole('button', { name: 'Mostrar u ocultar el menú' }).click()
  await expect(menu).toBeInViewport()
  await menu.getByRole('link', { name: 'Inicio' }).click()
  await expect(page).toHaveURL('/')
})
