import { expect, test } from '@playwright/test'

test('la página de inicio carga y muestra el título', async ({ page }) => {
  await page.goto('/')

  await expect(page).toHaveTitle('Cuadro de mando')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Cuadro de mando')
})
