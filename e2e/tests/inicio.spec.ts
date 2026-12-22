import { expect, test } from '@playwright/test'

test('la página de inicio muestra la cabecera, el menú y el usuario', async ({ page }) => {
  await page.goto('/')

  await expect(page).toHaveTitle('Cuadro de mando')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Cuadro de mando')
  const menu = page.getByRole('navigation', { name: 'Menú principal' })
  await expect(menu.getByRole('link', { name: 'Inicio' })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Usuarios' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Menú de usuario' })).toBeVisible()
})

test('muestra la versión y el estado del sistema', async ({ page }) => {
  await page.goto('/')

  await expect(page.getByTestId('app-version')).toContainText('Versión')
  await expect(page.getByText('Disponible')).toHaveCount(2)
})

test('las rutas desconocidas muestran la página 404', async ({ page }) => {
  await page.goto('/no/existe')

  await expect(page.getByRole('heading', { name: 'Página no encontrada' })).toBeVisible()
  await page.getByRole('link', { name: 'Volver al inicio' }).click()
  await expect(page).toHaveURL('/')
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
